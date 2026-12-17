#!/usr/bin/env bash
# Captura el estado del clúster para la prueba de alta disponibilidad.
#
# Uso:
#   bash scripts/plataforma/ha/estado.sh [fichero-de-salida]
#
# Por defecto guarda en docs/plataforma/evidencias/49/estado-<UTC>.txt.
# No falla si un nodo está caído: precisamente sirve para documentarlo.
set -uo pipefail

RAIZ="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)"
ES_URL_ORIGINAL="${ES_URL:-}"
ES_CA_CERT_ORIGINAL="${ES_CA_CERT:-}"
KIBANA_URL_ORIGINAL="${KIBANA_URL:-}"
if [[ -f "$RAIZ/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$RAIZ/.env"
  set +a
fi

ES_URL="${ES_URL_ORIGINAL:-${ES_URL:-http://127.0.0.1:9200}}"
ES_CA_CERT="${ES_CA_CERT_ORIGINAL:-${ES_CA_CERT:-$RAIZ/certs/ca.crt}}"
KIBANA_URL="${KIBANA_URL_ORIGINAL:-${KIBANA_URL:-http://127.0.0.1:5601}}"
SALIDA="${1:-$RAIZ/docs/plataforma/evidencias/49/estado-$(date -u +%Y%m%dT%H%M%SZ).txt}"
mkdir -p "$(dirname "$SALIDA")"

CURL=(curl -sS --max-time 15)
if [[ -f "$ES_CA_CERT" ]]; then
  CURL+=(--cacert "$ES_CA_CERT")
fi
if [[ "$ES_URL" == https://* ]]; then
  : "${DEV_API_KEY:?Carga la clave de solo lectura para capturar el estado del clúster}"
  clave="$DEV_API_KEY"
  if [[ "$clave" == *:* ]]; then
    clave="$(printf '%s' "$clave" | base64 -w0)"
  fi
  CURL+=(-H "Authorization: ApiKey $clave")
fi

ejecutar() {
  echo
  echo "== $1 =="
  shift
  "$@" 2>&1 || echo "(sin respuesta)"
}

{
  echo "Prueba de alta disponibilidad de EngineX"
  echo "Fecha UTC: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "Clúster:   $ES_URL"
  echo "Kibana:    $KIBANA_URL"

  ejecutar "cluster/health" "${CURL[@]}" "$ES_URL/_cluster/health?pretty"
  ejecutar "cat/nodes" "${CURL[@]}" "$ES_URL/_cat/nodes?v&h=name,ip,node.role,master,heap.percent,disk.avail"
  ejecutar "cat/shards de los índices principales" "${CURL[@]}" \
    "$ES_URL/_cat/shards/enginex-manuales,enginex-evaluacion-audi,enginex-catalogo,enginex-historial,enginex-historial-chats,enginex-documents?v&h=index,shard,prirep,state,node"

  echo
  echo "== count por índice =="
  for indice in enginex-manuales enginex-evaluacion-audi enginex-catalogo enginex-historial enginex-historial-chats enginex-documents; do
    total="$("${CURL[@]}" "$ES_URL/$indice/_count" | python3 -c 'import json,sys
try:
    print(json.load(sys.stdin)["count"])
except Exception:
    print("error")' 2>/dev/null)"
    printf '%-28s %s\n' "$indice" "$total"
  done

  echo
  echo "== búsqueda real en manuales =="
  "${CURL[@]}" -X POST "$ES_URL/enginex-manuales/_search" \
    -H 'Content-Type: application/json' \
    -d '{"size":1,"_source":["make","model","year","page","document_page"],"query":{"match":{"text":"brake"}}}' \
    | python3 -c 'import json,sys
try:
    d = json.load(sys.stdin)
    print("total:", d["hits"]["total"])
    for h in d["hits"]["hits"]:
        print("hit:", h["_source"])
except Exception as error:
    print("error:", error)' 2>&1

  echo
  echo "== búsqueda real en catálogo =="
  "${CURL[@]}" -X POST "$ES_URL/enginex-catalogo/_search" \
    -H 'Content-Type: application/json' \
    -d '{"size":1,"_source":["make","model","yearFrom","bodyType"]}' \
    | python3 -c 'import json,sys
try:
    d = json.load(sys.stdin)
    print("total:", d["hits"]["total"])
    for h in d["hits"]["hits"]:
        print("hit:", h["_source"])
except Exception as error:
    print("error:", error)' 2>&1

  ejecutar "API de estado de Kibana" curl -sS --max-time 15 "$KIBANA_URL/api/status"
} | tee "$SALIDA"

echo
echo "Estado guardado en $SALIDA"
