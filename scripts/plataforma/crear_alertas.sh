#!/usr/bin/env bash
# Crea el conector de índice y las reglas de alerta de EngineX.
#
# Uso:
#   bash scripts/plataforma/crear_alertas.sh
#
# Requisitos:
#   - Seguridad activada y XPACK_ENCRYPTEDSAVEDOBJECTS_ENCRYPTIONKEY definida.
#   - La comprobación /api/alerting/_health debe devolver
#     has_permanent_encryption_key=true. Sin esa clave, Kibana no puede guardar
#     reglas ni conectores (HTTP 500).
#
# Es idempotente: busca por nombre y actualiza en lugar de duplicar.
set -euo pipefail

RAIZ="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
if [[ -f "$RAIZ/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$RAIZ/.env"
  set +a
fi

KIBANA_URL="${KIBANA_URL:-http://127.0.0.1:5601}"
CURL=(curl -sS -H 'kbn-xsrf: true' -H 'Content-Type: application/json')
if [[ -n "${KIBANA_USER:-}" ]]; then
  CURL+=(-u "$KIBANA_USER:${KIBANA_PASSWORD:-}")
fi

salud="$("${CURL[@]}" "$KIBANA_URL/api/alerting/_health")"
if ! printf '%s' "$salud" | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d.get("has_permanent_encryption_key") else 1)'; then
  echo "ERROR: Kibana no tiene una clave de cifrado permanente." >&2
  echo "Activa la seguridad y define XPACK_ENCRYPTEDSAVEDOBJECTS_ENCRYPTIONKEY." >&2
  echo "Sin ella, las reglas y los conectores devuelven HTTP 500." >&2
  exit 1
fi

# 1. Conector de índice.
conectores="$("${CURL[@]}" "$KIBANA_URL/api/actions/connectors")"
id_conector="$(printf '%s' "$conectores" | python3 -c '
import json, sys
for conector in json.load(sys.stdin):
    if conector.get("name") == "EngineX - Alertas":
        print(conector["id"]); break
')"

cuerpo_conector='{"name":"EngineX - Alertas","connector_type_id":".index","config":{"index":"enginex-alertas","refresh":true,"executionTimeField":"@timestamp"},"secrets":{}}'
if [[ -n "$id_conector" ]]; then
  "${CURL[@]}" -X PUT "$KIBANA_URL/api/actions/connector/$id_conector" -d "$cuerpo_conector" > /dev/null
  echo "OK     conector EngineX - Alertas (actualizado)"
else
  id_conector="$("${CURL[@]}" -X POST "$KIBANA_URL/api/actions/connector" -d "$cuerpo_conector" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')"
  echo "OK     conector EngineX - Alertas (creado)"
fi

# 2. Reglas. El mensaje se escribe en enginex-alertas.
reglas="$("${CURL[@]}" "$KIBANA_URL/api/alerting/rules/_find?per_page=100")"

crear_regla() {
  local nombre="$1" params="$2" mensaje="$3"
  local id
  id="$(printf '%s' "$reglas" | python3 -c '
import json, sys
nombre = sys.argv[1]
for regla in json.load(sys.stdin).get("data", []):
    if regla.get("name") == nombre:
        print(regla["id"]); break
' "$nombre")"

  local cuerpo
  cuerpo="$(python3 -c '
import json, sys
nombre, params, mensaje, conector = sys.argv[1:5]
print(json.dumps({
    "name": nombre,
    "rule_type_id": ".index-threshold",
    "consumer": "alerts",
    "schedule": {"interval": "1m"},
    "params": json.loads(params),
    "actions": [{
        "id": conector,
        "group": "threshold_met",
        "params": {"message": mensaje},
    }],
    "tags": ["enginex"],
    "notify_when": "onActiveAlert",
}, ensure_ascii=False))
' "$nombre" "$params" "$mensaje" "$id_conector")"

  if [[ -n "$id" ]]; then
    "${CURL[@]}" -X PUT "$KIBANA_URL/api/alerting/rule/$id" -d "$cuerpo" > /dev/null
    echo "OK     regla $nombre (actualizada)"
  else
    "${CURL[@]}" -X POST "$KIBANA_URL/api/alerting/rule" -d "$cuerpo" > /dev/null
    echo "OK     regla $nombre (creada)"
  fi
}

crear_regla "EngineX - CPU alta" \
  '{"index":["metricbeat-*"],"timeField":"@timestamp","aggType":"avg","aggField":"system.cpu.total.pct","groupBy":"host.name","termSize":10,"threshold":[0.8],"thresholdComparator":">","timeWindowSize":5,"timeWindowUnit":"m","filter":"metricset.name: cpu"}' \
  "CPU media superior al 80 % durante 5 minutos en {{context.group}}."

crear_regla "EngineX - Disco lleno" \
  '{"index":["metricbeat-*"],"timeField":"@timestamp","aggType":"avg","aggField":"system.filesystem.used.pct","groupBy":"host.name","termSize":10,"threshold":[0.85],"thresholdComparator":">","timeWindowSize":5,"timeWindowUnit":"m","filter":"metricset.name: filesystem"}' \
  "Uso de disco superior al 85 % durante 5 minutos en {{context.group}}."

crear_regla "EngineX - Sin logs de scraping" \
  '{"index":["enginex-scraping-logs-*"],"timeField":"@timestamp","aggType":"count","groupBy":"all","threshold":[1],"thresholdComparator":"<","timeWindowSize":24,"timeWindowUnit":"h"}' \
  "No han llegado logs del scraper en las últimas 24 horas."

echo
echo "La regla de 'menos de 3 nodos' no se crea con .index-threshold porque esa"
echo "agregación no cuenta valores distintos. Se documenta la alternativa en"
echo "docs/plataforma/alertas.md."
