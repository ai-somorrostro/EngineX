#!/usr/bin/env bash
# Crea o actualiza los data views de Kibana que usan los dashboards.
#
# Uso:
#   bash scripts/plataforma/crear_data_views.sh
#
# Variables:
#   KIBANA_URL   por defecto http://127.0.0.1:5601
#   KIBANA_USER  usuario si la seguridad está activada (por defecto vacío)
#   KIBANA_PASSWORD
#
# Es idempotente: busca por nombre o por patrón y actualiza el data view
# existente para no romper las referencias de las visualizaciones ya creadas.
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
if [[ "$KIBANA_URL" == https://* ]]; then
  ca="${KIBANA_CA_CERT:-${ES_CA_CERT:-}}"
  if [[ -n "$ca" ]]; then CURL+=(--cacert "$ca"); fi
fi
if [[ -n "${KIBANA_USER:-}" ]]; then
  CURL+=(-u "$KIBANA_USER:${KIBANA_LOGIN_PASSWORD:-${KIBANA_PASSWORD:-}}")
fi

# name|title|timeFieldName|texto para localizar el data view existente
DATA_VIEWS=(
  "EngineX - Catálogo|enginex-catalogo*||enginex-catalogo*"
  "EngineX - Logs de scraping|enginex-scraping-logs-*|@timestamp|enginex-scraping-logs-*"
  "EngineX - Errores de scraping|enginex-scraping-errores-*|@timestamp|enginex-scraping-errores-*"
  "EngineX - Alertas|enginex-alertas|@timestamp|enginex-alertas"
  "EngineX - Historial de preguntas|enginex-historial|fecha|EngineX - Historial consultas"
  "EngineX - Conversaciones|enginex-historial-chats|fecha|EngineX - Conversaciones"
  "EngineX - Métricas|metricbeat-*|@timestamp|metricbeat-*"
  "EngineX - GPU|enginex-gpu-metricas-*|@timestamp|enginex-gpu-metricas-*"
)

existentes="$("${CURL[@]}" "$KIBANA_URL/api/data_views")"

for definicion in "${DATA_VIEWS[@]}"; do
  IFS='|' read -r nombre patron campo_tiempo pista <<< "$definicion"
  id="$(printf '%s' "$existentes" | python3 -c '
import json, sys
nombre, patron, pista = sys.argv[1:4]
datos = json.load(sys.stdin)
for vista in datos.get("data_view", []):
    if vista.get("name") == nombre or vista.get("title") == patron or vista.get("name") == pista or vista.get("title") == pista:
        print(vista["id"])
        break
' "$nombre" "$patron" "$pista")"

  cuerpo="$(python3 -c '
import json, sys
nombre, patron, campo = sys.argv[1:4]
vista = {"name": nombre, "title": patron}
if campo:
    vista["timeFieldName"] = campo
print(json.dumps({"data_view": vista, "refresh_fields": True}))
' "$nombre" "$patron" "$campo_tiempo")"

  if [[ -n "$id" ]]; then
    respuesta="$("${CURL[@]}" -X POST "$KIBANA_URL/api/data_views/data_view/$id" -d "$cuerpo")"
    accion="actualizado"
  else
    respuesta="$("${CURL[@]}" -X POST "$KIBANA_URL/api/data_views/data_view" -d "$cuerpo")"
    accion="creado"
  fi

  if printf '%s' "$respuesta" | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if "data_view" in d else 1)' 2>/dev/null; then
    id_final="$(printf '%s' "$respuesta" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data_view"]["id"])')"
    printf 'OK  %-34s %-24s %s\n' "$nombre" "$patron" "$accion ($id_final)"
  else
    printf 'ERROR %s\n%s\n' "$nombre" "$respuesta" >&2
    exit 1
  fi
done
