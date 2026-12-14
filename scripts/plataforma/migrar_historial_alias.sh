#!/usr/bin/env bash
# Migra el historial de preguntas a un alias con rollover:
#   enginex-historial (índice) -> enginex-historial-000001 + alias enginex-historial
#
# Es reversible: si algo falla antes del cambio de alias, el índice original no
# se toca. Después del cambio, el original se elimina en la misma petición
# _aliases que crea el alias, así que no queda un estado intermedio.
#
# Requisitos:
#   - Plantilla enginex-historial y política enginex-historial-policy cargadas.
#   - La API del asistente parada o sin escribir en el historial.
#
# Uso:
#   bash scripts/plataforma/migrar_historial_alias.sh
set -euo pipefail

RAIZ="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
if [[ -f "$RAIZ/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$RAIZ/.env"
  set +a
fi

ES_URL="${ES_URL:-https://127.0.0.1:9200}"
ES_CA_CERT="${ES_CA_CERT:-$RAIZ/certs/ca.crt}"
ORIGEN="${ORIGEN:-enginex-historial}"
DESTINO="${DESTINO:-enginex-historial-000001}"
ALIAS="${ALIAS:-enginex-historial}"

if [[ -z "${ELASTIC_PASSWORD:-}" ]]; then
  read -r -s -p "Contraseña de elastic: " ELASTIC_PASSWORD
  echo
fi

CURL=(curl -sS -u "elastic:${ELASTIC_PASSWORD}")
if [[ -f "$ES_CA_CERT" ]]; then
  CURL+=(--cacert "$ES_CA_CERT")
fi

json() {
  python3 -c "import sys,json; d=json.load(sys.stdin); print($1)"
}

contar() {
  "${CURL[@]}" "$ES_URL/$1/_count" | json 'd["count"]'
}

existe() {
  local codigo
  codigo="$("${CURL[@]}" -o /dev/null -w '%{http_code}' "$ES_URL/$1")"
  [[ "$codigo" == "200" ]]
}

echo "Clúster: $ES_URL"
echo "Origen:  $ORIGEN"
echo "Destino: $DESTINO"
echo "Alias:   $ALIAS"

if ! existe "_index_template/enginex-historial"; then
  echo "ERROR: falta la plantilla enginex-historial. Ejecuta cargar_plantillas.sh." >&2
  exit 1
fi
if ! existe "_ilm/policy/enginex-historial-policy"; then
  echo "ERROR: falta la política enginex-historial-policy. Ejecuta cargar_ilm.sh." >&2
  exit 1
fi

# Caso ya migrado.
if existe "_alias/$ALIAS"; then
  indices="$("${CURL[@]}" "$ES_URL/_alias/$ALIAS" | python3 -c 'import sys,json; print(" ".join(json.load(sys.stdin).keys()))')"
  if [[ "$indices" == "$DESTINO" ]]; then
    echo "Ya está migrado: el alias $ALIAS apunta a $DESTINO."
    "${CURL[@]}" "$ES_URL/_cat/aliases/$ALIAS?v"
    exit 0
  fi
  echo "ERROR: el alias $ALIAS ya existe y apunta a: $indices" >&2
  echo "Revisa el estado antes de continuar; no se ha tocado nada." >&2
  exit 1
fi

if ! existe "$ORIGEN"; then
  echo "ERROR: no existe el índice $ORIGEN ni el alias $ALIAS." >&2
  echo "Si el historial está vacío, créalo a mano con el alias de escritura." >&2
  exit 1
fi

if existe "$DESTINO"; then
  echo "ERROR: $DESTINO ya existe. Bórralo o revisa una migración anterior." >&2
  exit 1
fi

antes="$(contar "$ORIGEN")"
echo "Documentos en el origen: $antes"

echo "Creando $DESTINO con la plantilla actual..."
"${CURL[@]}" -X PUT "$ES_URL/$DESTINO" \
  -H 'Content-Type: application/json' -d '{}' > /dev/null

echo "Reindexando..."
respuesta="$("${CURL[@]}" -X POST "$ES_URL/_reindex?wait_for_completion=false&refresh=true&slices=auto" \
  -H 'Content-Type: application/json' \
  -d "{\"source\":{\"index\":\"$ORIGEN\"},\"dest\":{\"index\":\"$DESTINO\"}}")"
tarea="$(printf '%s' "$respuesta" | json 'd["task"]')"
echo "Tarea: $tarea"

while true; do
  estado="$("${CURL[@]}" "$ES_URL/_tasks/$tarea")"
  completada="$(printf '%s' "$estado" | json 'd["completed"]')"
  [[ "$completada" == "True" ]] && break
  echo "  ... reindexando"
  sleep 3
done

despues="$(contar "$DESTINO")"
echo "Documentos en el destino: $despues"

if [[ "$antes" != "$despues" ]]; then
  echo "ABORTADO: los conteos no coinciden ($antes != $despues)." >&2
  echo "El índice original $ORIGEN sigue intacto. Revisa $DESTINO y bórralo." >&2
  exit 1
fi

echo "Conteos iguales. Moviendo el alias en una sola petición..."
"${CURL[@]}" -X POST "$ES_URL/_aliases" -H 'Content-Type: application/json' -d "{
  \"actions\": [
    { \"remove_index\": { \"index\": \"$ORIGEN\" } },
    { \"add\": { \"index\": \"$DESTINO\", \"alias\": \"$ALIAS\", \"is_write_index\": true } }
  ]
}" > /dev/null

echo "Hecho. El alias $ALIAS apunta a $DESTINO con is_write_index=true."
"${CURL[@]}" "$ES_URL/_cat/aliases/$ALIAS?v"
"${CURL[@]}" "$ES_URL/$ALIAS/_ilm/explain?pretty" | head -40
