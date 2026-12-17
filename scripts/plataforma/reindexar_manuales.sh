#!/usr/bin/env bash
# Copia los manuales a un segundo índice. El índice de servicio sigue activo.
set -euo pipefail

RAIZ="$(cd -- "$(dirname -- "$0")/../.." && pwd)"
ES_URL_ORIGINAL="${ES_URL:-}"
ES_CA_CERT_ORIGINAL="${ES_CA_CERT:-}"
if [[ -f "$RAIZ/.env" ]]; then
  set -a
  source "$RAIZ/.env"
  set +a
fi

ES_URL="${ES_URL_ORIGINAL:-${ES_URL:-http://127.0.0.1:9200}}"
ES_CA_CERT="${ES_CA_CERT_ORIGINAL:-${ES_CA_CERT:-$RAIZ/certs/ca.crt}}"
ORIGEN="${ORIGEN:-enginex-manuales}"
DESTINO="${DESTINO:-enginex-manuales-v2}"
CURL=(curl --fail-with-body --silent --show-error -H 'Content-Type: application/json')

if [[ "$ES_URL" == https://* ]]; then
  : "${ES_MAINTENANCE_API_KEY:?Hace falta una clave con lectura del origen y escritura en el destino}"
  clave="$ES_MAINTENANCE_API_KEY"
  if [[ "$clave" == *:* ]]; then
    clave="$(printf '%s' "$clave" | base64 -w0)"
  fi
  CURL+=(--cacert "$ES_CA_CERT" -H "Authorization: ApiKey $clave")
fi

[[ "$ORIGEN" != "$DESTINO" && "$DESTINO" =~ ^enginex-manuales-[a-z0-9-]+$ ]]
[[ "$ORIGEN" =~ ^enginex-manuales(-[a-z0-9-]+)?$ ]]

analizador_correcto() {
  jq -e 'any(.. | objects; .analyzer? == "enginex_ingles" and .search_analyzer? == "enginex_ingles_busqueda")' >/dev/null
}

contar() {
  "${CURL[@]}" "$ES_URL/$1/_count" | jq -er .count
}

if ! "${CURL[@]}" -I "$ES_URL/$DESTINO" >/dev/null; then
  "${CURL[@]}" -X POST "$ES_URL/_index_template/_simulate_index/$DESTINO" | analizador_correcto
  "${CURL[@]}" -X PUT --data '{}' "$ES_URL/$DESTINO"
fi
"${CURL[@]}" "$ES_URL/$DESTINO/_mapping/field/text" | analizador_correcto

antes="$(contar "$ORIGEN")"
cuerpo="$(jq -cn --arg origen "$ORIGEN" --arg destino "$DESTINO" \
  '{source:{index:$origen},dest:{index:$destino}}')"
tarea="$("${CURL[@]}" --data "$cuerpo" \
  "$ES_URL/_reindex?wait_for_completion=false&slices=1&requests_per_second=${REINDEX_POR_SEGUNDO:-1250}" | jq -er .task)"
printf 'Reindexado %s → %s: %s (%s documentos al inicio)\n' "$ORIGEN" "$DESTINO" "$tarea" "$antes"

while true; do
  estado="$("${CURL[@]}" "$ES_URL/_tasks/$tarea")"
  if jq -e '.completed' <<< "$estado" >/dev/null; then
    jq -e 'select(.error == null and (.response.failures | length == 0)) |
      .response | {total,created,updated,version_conflicts,timed_out}' <<< "$estado"
    break
  fi
  sleep 5
done

"${CURL[@]}" -X POST "$ES_URL/$DESTINO/_refresh" >/dev/null
despues="$(contar "$DESTINO")"
echo "Origen: $(contar "$ORIGEN"). Destino: $despues."
if [[ "$antes" != "$despues" || "$antes" != "$(contar "$ORIGEN")" ]]; then
  echo 'Los conteos han cambiado. Repite con las escrituras pausadas antes del cambio de alias.' >&2
  exit 1
fi
echo 'Copia preparada. El índice de servicio sigue activo.'
