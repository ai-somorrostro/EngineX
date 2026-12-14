#!/usr/bin/env bash
# Reindexa enginex-manuales a enginex-manuales-v2 y mueve el alias solo si los
# conteos coinciden. Pensado para la plantilla nueva de manuales.
#
# Requisitos:
#   - El asistente no debe estar indexando mientras se ejecuta.
#   - La plantilla enginex-manuales debe estar cargada.
#
# Uso:
#   bash scripts/plataforma/reindexar_manuales.sh
set -euo pipefail

RAIZ="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
if [[ -f "$RAIZ/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$RAIZ/.env"
  set +a
fi

ES_URL="${ES_URL:-http://127.0.0.1:9200}"
ORIGEN="${ORIGEN:-enginex-manuales}"
DESTINO="${DESTINO:-enginex-manuales-v2}"
ALIAS="${ALIAS:-enginex-manuales}"

CURL=(curl -sS)
if [[ -n "${ELASTIC_PASSWORD:-}" ]]; then
  CURL+=(-u "elastic:${ELASTIC_PASSWORD}")
fi
if [[ -f "$RAIZ/certs/ca.crt" ]]; then
  CURL+=(--cacert "$RAIZ/certs/ca.crt")
fi

contar() {
  "${CURL[@]}" "$ES_URL/$1/_count" | python3 -c 'import sys,json; print(json.load(sys.stdin)["count"])'
}

echo "Origen:  $ORIGEN"
echo "Destino: $DESTINO"
echo "Alias:   $ALIAS"

if ! "${CURL[@]}" "$ES_URL/$DESTINO" > /dev/null 2>&1; then
  echo "Creando $DESTINO con la plantilla actual..."
  "${CURL[@]}" -X PUT "$ES_URL/$DESTINO" -H 'Content-Type: application/json' -d '{}' > /dev/null
fi

antes="$(contar "$ORIGEN")"
echo "Documentos en el origen: $antes"

respuesta="$("${CURL[@]}" -X POST "$ES_URL/_reindex?wait_for_completion=false&slices=auto" \
  -H 'Content-Type: application/json' \
  -d "{\"source\":{\"index\":\"$ORIGEN\"},\"dest\":{\"index\":\"$DESTINO\"}}")"
tarea="$(printf '%s' "$respuesta" | python3 -c 'import sys,json; print(json.load(sys.stdin)["task"])')"
echo "Tarea de reindexado: $tarea"

while true; do
  estado="$("${CURL[@]}" "$ES_URL/_tasks/$tarea")"
  completada="$(printf '%s' "$estado" | python3 -c 'import sys,json; print(json.load(sys.stdin)["completed"])')"
  if [[ "$completada" == "True" ]]; then
    break
  fi
  echo "  ... reindexando"
  sleep 5
done

despues="$(contar "$DESTINO")"
echo "Documentos en el destino: $despues"

if [[ "$antes" != "$despues" ]]; then
  echo "ABORTADO: los conteos no coinciden ($antes != $despues). No se toca el alias."
  echo "Revisa $ES_URL/$DESTINO antes de volver a intentarlo."
  exit 1
fi

echo "Conteos iguales. Moviendo el alias en una sola peticion..."
"${CURL[@]}" -X POST "$ES_URL/_aliases" -H 'Content-Type: application/json' -d "{
  \"actions\": [
    { \"remove_index\": { \"index\": \"$ORIGEN\" } },
    { \"add\": { \"index\": \"$DESTINO\", \"alias\": \"$ALIAS\" } }
  ]
}" > /dev/null

echo "Hecho. El alias $ALIAS apunta a $DESTINO."
"${CURL[@]}" "$ES_URL/_cat/aliases/$ALIAS?v"
