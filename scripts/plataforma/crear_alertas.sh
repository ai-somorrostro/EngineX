#!/usr/bin/env bash
# Crea o actualiza el conector de índice y las reglas de alerta de EngineX.
set -euo pipefail

RAIZ="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
URL_SOLICITADA="${KIBANA_URL:-}"
if [[ -f "$RAIZ/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$RAIZ/.env"
  set +a
fi

KIBANA_URL="${URL_SOLICITADA:-${KIBANA_URL:-http://127.0.0.1:5601}}"
CURL=(curl -sS --connect-timeout 5 --max-time 30 -H 'kbn-xsrf: true' -H 'Content-Type: application/json')
if [[ "$KIBANA_URL" == https://* ]]; then
  ca="${KIBANA_CA_CERT:-${ES_CA_CERT:-}}"
  if [[ -n "$ca" ]]; then CURL+=(--cacert "$ca"); fi
fi
if [[ -n "${KIBANA_USER:-}" ]]; then
  CURL+=(-u "$KIBANA_USER:${KIBANA_LOGIN_PASSWORD:-${KIBANA_PASSWORD:-}}")
fi

api_request() {
  local method="$1" url="$2" body="${3:-}" response_file status response
  response_file="$(mktemp)"
  if [[ -n "$body" ]]; then
    if ! status="$("${CURL[@]}" -o "$response_file" -w '%{http_code}' -X "$method" "$url" -d "$body")"; then
      rm -f "$response_file"
      printf 'ERROR de conexión en %s %s\n' "$method" "$url" >&2
      return 1
    fi
  else
    if ! status="$("${CURL[@]}" -o "$response_file" -w '%{http_code}' -X "$method" "$url")"; then
      rm -f "$response_file"
      printf 'ERROR de conexión en %s %s\n' "$method" "$url" >&2
      return 1
    fi
  fi
  response="$(cat "$response_file")"
  rm -f "$response_file"
  if [[ ! "$status" =~ ^2[0-9][0-9]$ ]]; then
    printf 'ERROR HTTP %s: %s\n' "$status" "$response" >&2
    return 1
  fi
  printf '%s' "$response"
}

salud="$(api_request GET "$KIBANA_URL/api/alerting/_health")"
if ! printf '%s' "$salud" | python3 -c '
import json, sys
d = json.load(sys.stdin)
framework = d.get("alerting_framework_health", {})
healthy = d.get("has_permanent_encryption_key") and all(
    framework.get(key, {}).get("status") == "ok"
    for key in ("decryption_health", "execution_health", "read_health")
)
sys.exit(0 if healthy else 1)
'; then
  echo 'ERROR: Kibana no tiene la clave permanente o el motor de alertas no está sano.' >&2
  exit 1
fi

validar_objeto() {
  local objeto="$1" nombre="$2" id="${3:-}" clase="$4"
  python3 -c '
import json, sys

nombre, id_esperado, clase = sys.argv[1:]
try:
    objeto = json.load(sys.stdin)
    objeto_id = objeto.get("id")
    if not isinstance(objeto_id, str) or not objeto_id:
        raise ValueError("falta el ID")
    if objeto.get("name") != nombre or (id_esperado and objeto_id != id_esperado):
        raise ValueError("el nombre o el ID no coincide")
    if clase == "regla":
        if objeto.get("rule_type_id") != ".index-threshold" or objeto.get("enabled") is not True:
            raise ValueError("la regla debe estar habilitada y ser Index threshold")
    elif objeto.get("connector_type_id") != ".index":
        raise ValueError("el conector debe ser de tipo Index")
    print(objeto_id)
except (ValueError, AttributeError) as error:
    print(f"ERROR: Kibana no confirmó {nombre}: {error}", file=sys.stderr)
    sys.exit(1)
' "$nombre" "$id" "$clase" <<<"$objeto"
}

# Conector de índice para consultar las transiciones en enginex-alertas.
conectores="$(api_request GET "$KIBANA_URL/api/actions/connectors")"
id_conector="$(printf '%s' "$conectores" | python3 -c '
import json, sys
for connector in json.load(sys.stdin):
    if connector.get("name") == "EngineX - Alertas":
        print(connector["id"])
        break
')"
cuerpo_conector='{"name":"EngineX - Alertas","config":{"index":"enginex-alertas","refresh":true,"executionTimeField":"@timestamp"},"secrets":{}}'
if [[ -n "$id_conector" ]]; then
  respuesta="$(api_request PUT "$KIBANA_URL/api/actions/connector/$id_conector" "$cuerpo_conector")"
  validar_objeto "$respuesta" "EngineX - Alertas" "$id_conector" conector >/dev/null
  echo 'OK conector EngineX - Alertas'
else
  cuerpo_conector_crear='{"name":"EngineX - Alertas","connector_type_id":".index","config":{"index":"enginex-alertas","refresh":true,"executionTimeField":"@timestamp"},"secrets":{}}'
  respuesta="$(api_request POST "$KIBANA_URL/api/actions/connector" "$cuerpo_conector_crear")"
  id_conector="$(validar_objeto "$respuesta" "EngineX - Alertas" "" conector)"
  echo 'OK conector EngineX - Alertas creado'
fi

reglas="$(api_request GET "$KIBANA_URL/api/alerting/rules/_find?per_page=100")"

crear_regla() {
  local nombre="$1" params="$2" id modo cuerpo respuesta
  id="$(printf '%s' "$reglas" | python3 -c '
import json, sys
name = sys.argv[1]
for rule in json.load(sys.stdin).get("data", []):
    if rule.get("name") == name:
        print(rule["id"])
        break
' "$nombre")"

  if [[ -n "$id" ]]; then
    modo=update
  else
    id="$(python3 -c 'import uuid; print(uuid.uuid4())')"
    modo=create
  fi

  cuerpo="$(python3 -c '
import json, sys
mode, name, params_text, connector_id = sys.argv[1:5]
rule = {
    "name": name,
    "schedule": {"interval": "1m"},
    "params": json.loads(params_text),
    "actions": [{
        "id": connector_id,
        "group": "threshold met",
        "frequency": {"notify_when": "onActionGroupChange", "summary": False},
        "params": {"documents": [{
            "rule_id": "{{rule.id}}",
            "rule_name": "{{rule.name}}",
            "alert_group": "{{context.group}}",
            "message": "{{context.message}}"
        }]}
    }],
    "tags": ["enginex"]
}
if mode == "create":
    rule["rule_type_id"] = ".index-threshold"
    rule["consumer"] = "alerts"
print(json.dumps(rule, ensure_ascii=False))
' "$modo" "$nombre" "$params" "$id_conector")"

  if [[ "$modo" == update ]]; then
    respuesta="$(api_request PUT "$KIBANA_URL/api/alerting/rule/$id" "$cuerpo")"
    validar_objeto "$respuesta" "$nombre" "$id" regla >/dev/null
    printf 'OK regla %s actualizada\n' "$nombre"
  else
    respuesta="$(api_request POST "$KIBANA_URL/api/alerting/rule/$id" "$cuerpo")"
    validar_objeto "$respuesta" "$nombre" "$id" regla >/dev/null
    printf 'OK regla %s creada\n' "$nombre"
  fi
}

crear_regla 'EngineX - CPU alta' \
  '{"index":["metricbeat-*"],"timeField":"@timestamp","aggType":"avg","aggField":"system.cpu.total.norm.pct","filterKuery":"metricset.name : \"cpu\" and system.cpu.total.norm.pct : *","groupBy":"top","termField":"host.name","termSize":10,"threshold":[0.8],"thresholdComparator":">","timeWindowSize":5,"timeWindowUnit":"m"}'

crear_regla 'EngineX - Disco lleno' \
  '{"index":["metricbeat-*"],"timeField":"@timestamp","aggType":"max","aggField":"system.filesystem.used.pct","filterKuery":"metricset.name : \"filesystem\" and system.filesystem.used.pct : *","groupBy":"top","termField":"host.name","termSize":50,"threshold":[0.85],"thresholdComparator":">","timeWindowSize":5,"timeWindowUnit":"m"}'

crear_regla 'EngineX - Sin logs de scraping' \
  '{"index":["enginex-scraping-logs-*"],"timeField":"@timestamp","aggType":"count","groupBy":"all","threshold":[1],"thresholdComparator":"<","timeWindowSize":24,"timeWindowUnit":"h"}'

crear_regla 'EngineX - Metricbeat sin datos' \
  '{"index":["metricbeat-*"],"timeField":"@timestamp","aggType":"count","groupBy":"all","threshold":[1],"thresholdComparator":"<","timeWindowSize":5,"timeWindowUnit":"m"}'

# Aviso inmediato si aparece una línea que no se ha podido interpretar.
crear_regla 'EngineX - Error de formato del scraper' \
  '{"index":["enginex-scraping-errores-*"],"timeField":"@timestamp","aggType":"count","groupBy":"all","threshold":[0],"thresholdComparator":">","timeWindowSize":30,"timeWindowUnit":"m"}'
