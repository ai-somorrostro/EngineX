#!/usr/bin/env bash
# Exporta los data views, dashboards, visualizaciones, reglas y conectores de
# Kibana a un NDJSON versionable.
#
# Uso:
#   bash scripts/plataforma/exportar_kibana.sh [ruta]
#
# Por defecto escribe en config/elk/kibana/saved_objects/enginex-dashboards.ndjson.
# El fichero no contiene secretos: los conectores exportan su configuración,
# pero las contraseñas y claves van en el keystore de Kibana.
set -euo pipefail

RAIZ="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
if [[ -f "$RAIZ/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$RAIZ/.env"
  set +a
fi

KIBANA_URL="${KIBANA_URL:-http://127.0.0.1:5601}"
SALIDA="${1:-$RAIZ/config/elk/kibana/saved_objects/enginex-dashboards.ndjson}"
mkdir -p "$(dirname "$SALIDA")"

CURL=(curl -sS -H 'kbn-xsrf: true' -H 'Content-Type: application/json')
if [[ "$KIBANA_URL" == https://* ]]; then
  ca="${KIBANA_CA_CERT:-${ES_CA_CERT:-}}"
  if [[ -n "$ca" ]]; then CURL+=(--cacert "$ca"); fi
fi
if [[ -n "${KIBANA_USER:-}" ]]; then
  CURL+=(-u "$KIBANA_USER:${KIBANA_LOGIN_PASSWORD:-${KIBANA_PASSWORD:-}}")
fi

tipos='["index-pattern","lens","dashboard","alerting_rule","action"]'
tipos_base='["index-pattern","lens","dashboard"]'

exportar() {
  local lista="$1"
  "${CURL[@]}" -o "$SALIDA" -w '%{http_code}' -X POST \
    "$KIBANA_URL/api/saved_objects/_export" \
    -d "{\"type\":$lista,\"includeReferencesDeep\":true,\"excludeExportDetails\":true}"
}

codigo="$(exportar "$tipos")"
if [[ "$codigo" != "200" ]]; then
  # Cuando las alertas están desactivadas (por ejemplo, sin seguridad), Kibana
  # rechaza los tipos alerting_rule/action. Se exportan los objetos visuales.
  codigo="$(exportar "$tipos_base")"
  if [[ "$codigo" == "200" ]]; then
    echo "AVISO: Kibana no permite exportar reglas y conectores; se exportan"
    echo "       solo data views, visualizaciones y dashboards."
  fi
fi

if [[ "$codigo" != "200" ]]; then
  echo "ERROR: la exportación ha devuelto HTTP $codigo" >&2
  head -c 500 "$SALIDA" >&2
  echo >&2
  rm -f "$SALIDA"
  exit 1
fi

lineas="$(python3 -c 'import sys; print(sum(1 for l in open(sys.argv[1], encoding="utf-8") if l.strip()))' "$SALIDA")"
echo "Exportados $lineas objetos en $SALIDA"
python3 - "$SALIDA" <<'PY'
import json
import sys
from collections import Counter

cuenta = Counter()
for linea in open(sys.argv[1], encoding="utf-8"):
    linea = linea.strip()
    if not linea:
        continue
    objeto = json.loads(linea)
    cuenta[objeto.get("type", "desconocido")] += 1
for tipo, total in sorted(cuenta.items()):
    print(f"  {tipo:<16} {total}")
PY
