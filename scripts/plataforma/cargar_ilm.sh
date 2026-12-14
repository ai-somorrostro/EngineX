#!/usr/bin/env bash
# Carga las políticas ILM de config/elk/elasticsearch/ilm en el clúster.
#
# Uso:
#   bash scripts/plataforma/cargar_ilm.sh
#
# Es idempotente: cada fichero se envía con PUT y sustituye la versión anterior.
set -euo pipefail

RAIZ="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
ILM="$RAIZ/config/elk/elasticsearch/ilm"

if [[ -f "$RAIZ/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$RAIZ/.env"
  set +a
fi

ES_URL="${ES_URL:-https://127.0.0.1:9200}"
ES_CA_CERT="${ES_CA_CERT:-$RAIZ/certs/ca.crt}"
CURL=(curl -sS -o /tmp/enginex_ilm_resp.json -w "%{http_code}")

if [[ -n "${ELASTIC_PASSWORD:-}" ]]; then
  CURL+=(-u "elastic:${ELASTIC_PASSWORD}")
fi
if [[ -f "$ES_CA_CERT" ]]; then
  CURL+=(--cacert "$ES_CA_CERT")
fi

if [[ ! -d "$ILM" ]]; then
  echo "ERROR: no existe $ILM" >&2
  exit 1
fi

errores=0
while IFS= read -r fichero; do
  [[ -z "$fichero" ]] && continue
  nombre="$(basename "$fichero" .json)"
  if ! python3 -m json.tool "$fichero" > /dev/null; then
    echo "ERROR  $nombre: JSON inválido"
    errores=$((errores + 1))
    continue
  fi

  codigo="$("${CURL[@]}" -X PUT "$ES_URL/_ilm/policy/$nombre" \
    -H 'Content-Type: application/json' --data-binary "@$fichero")"
  if [[ "$codigo" == "200" ]]; then
    echo "OK     $nombre"
  else
    echo "ERROR  $nombre (HTTP $codigo)"
    cat /tmp/enginex_ilm_resp.json
    echo
    errores=$((errores + 1))
  fi
done < <(find "$ILM" -name '*.json' | sort)

if [[ "$errores" -gt 0 ]]; then
  echo "Terminado con $errores error(es)."
  exit 1
fi
echo "Todas las políticas ILM se han cargado correctamente."
