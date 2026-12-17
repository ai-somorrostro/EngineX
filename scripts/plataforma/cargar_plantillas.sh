#!/usr/bin/env bash
# Carga las politicas ILM, los component templates y las plantillas de indice
# de config/elk/elasticsearch en el cluster indicado por ES_URL.
#
# Uso:
#   bash scripts/plataforma/cargar_plantillas.sh
#
# Es idempotente: cada fichero se envia con PUT y sustituye la version anterior.
set -euo pipefail

RAIZ="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
ELK="$RAIZ/config/elk/elasticsearch"

if [[ -f "$RAIZ/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$RAIZ/.env"
  set +a
fi

ES_URL="${ES_URL:-https://127.0.0.1:9200}"
CURL=(curl -sS -o /tmp/enginex_plantilla_resp.json -w "%{http_code}")

if [[ -n "${ELASTIC_PASSWORD:-}" ]]; then
  CURL+=(-u "elastic:${ELASTIC_PASSWORD}")
fi
ES_CA_CERT="${ES_CA_CERT:-$RAIZ/certs/ca.crt}"
if [[ -f "$ES_CA_CERT" ]]; then
  CURL+=(--cacert "$ES_CA_CERT")
fi

subir() {
  local tipo="$1" nombre="$2" ruta="$3"
  if ! python3 -m json.tool "$ruta" > /dev/null; then
    echo "ERROR  $tipo/$nombre: JSON invalido en $ruta"
    return 1
  fi
  local codigo
  codigo="$("${CURL[@]}" -X PUT "$ES_URL/$tipo/$nombre" \
    -H 'Content-Type: application/json' --data-binary "@$ruta")"
  if [[ "$codigo" == "200" || "$codigo" == "201" ]]; then
    echo "OK     $tipo/$nombre"
  else
    echo "ERROR  $tipo/$nombre (HTTP $codigo)"
    cat /tmp/enginex_plantilla_resp.json
    echo
    return 1
  fi
}

errores=0

# 1. Politicas ILM (si existen en el repo).
if [[ -d "$ELK/ilm" ]]; then
  while IFS= read -r fichero; do
    [[ -z "$fichero" ]] && continue
    nombre="$(basename "$fichero" .json)"
    subir "_ilm/policy" "$nombre" "$fichero" || errores=$((errores + 1))
  done < <(find "$ELK/ilm" -name '*.json' | sort)
fi

# 2. Component templates.
if [[ -d "$ELK/templates/components" ]]; then
  while IFS= read -r fichero; do
    [[ -z "$fichero" ]] && continue
    nombre="$(basename "$fichero" .json)"
    subir "_component_template" "$nombre" "$fichero" || errores=$((errores + 1))
  done < <(find "$ELK/templates/components" -name '*.json' | sort)
fi

# 3. Plantillas de indice.
if [[ -d "$ELK/templates/indices" ]]; then
  while IFS= read -r fichero; do
    [[ -z "$fichero" ]] && continue
    nombre="$(basename "$fichero" .json)"
    subir "_index_template" "$nombre" "$fichero" || errores=$((errores + 1))
  done < <(find "$ELK/templates/indices" -name '*.json' | sort)
fi

if [[ "$errores" -gt 0 ]]; then
  echo "Terminado con $errores error(es)."
  exit 1
fi
echo "Todas las plantillas se han cargado correctamente."
