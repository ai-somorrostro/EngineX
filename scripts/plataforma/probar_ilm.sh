#!/usr/bin/env bash
# Prueba el ciclo de vida con tiempos cortos sobre índices desechables:
#   - política enginex-ilmtest-policy: rollover al superar 1 documento
#   - índice enginex-ilmtest-000001 con alias enginex-ilmtest
#   - indices.lifecycle.poll_interval transitorio a 1m
#
# Al terminar restaura el intervalo y borra los índices y la política de prueba.
# La salida de _ilm/explain se imprime para guardarla como evidencia.
#
# Uso:
#   bash scripts/plataforma/probar_ilm.sh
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
POLITICA="enginex-ilmtest-policy"
ALIAS="enginex-ilmtest"

if [[ -z "${ELASTIC_PASSWORD:-}" ]]; then
  read -r -s -p "Contraseña de elastic: " ELASTIC_PASSWORD
  echo
fi

CURL=(curl -sS -u "elastic:${ELASTIC_PASSWORD}")
if [[ -f "$ES_CA_CERT" ]]; then
  CURL+=(--cacert "$ES_CA_CERT")
fi

limpiar() {
  for indice in enginex-ilmtest-000001 enginex-ilmtest-000002 enginex-ilmtest-000003; do
    "${CURL[@]}" -X DELETE "$ES_URL/$indice" > /dev/null 2>&1 || true
  done
  "${CURL[@]}" -X DELETE "$ES_URL/_ilm/policy/$POLITICA" > /dev/null 2>&1 || true
  "${CURL[@]}" -X PUT "$ES_URL/_cluster/settings" \
    -H 'Content-Type: application/json' \
    -d '{"transient":{"indices.lifecycle.poll_interval":null}}' > /dev/null 2>&1 || true
}
trap limpiar EXIT

echo "== 1. Intervalo de ILM a 1m =="
"${CURL[@]}" -X PUT "$ES_URL/_cluster/settings" \
  -H 'Content-Type: application/json' \
  -d '{"transient":{"indices.lifecycle.poll_interval":"1m"}}' > /dev/null

echo "== 2. Política de prueba =="
"${CURL[@]}" -X PUT "$ES_URL/_ilm/policy/$POLITICA" \
  -H 'Content-Type: application/json' -d '{
    "policy": {
      "phases": {
        "hot": {
          "min_age": "0ms",
          "actions": {
            "rollover": { "max_age": "1m", "max_docs": 1 },
            "set_priority": { "priority": 100 }
          }
        },
        "delete": {
          "min_age": "10m",
          "actions": { "delete": {} }
        }
      }
    }
  }' > /dev/null

echo "== 3. Índice de prueba con alias de escritura =="
for indice in enginex-ilmtest-000001 enginex-ilmtest-000002 enginex-ilmtest-000003; do
  "${CURL[@]}" -X DELETE "$ES_URL/$indice" > /dev/null 2>&1 || true
done
"${CURL[@]}" -X PUT "$ES_URL/enginex-ilmtest-000001" \
  -H 'Content-Type: application/json' -d "{
    \"aliases\": { \"$ALIAS\": { \"is_write_index\": true } },
    \"settings\": {
      \"index.lifecycle.name\": \"$POLITICA\",
      \"index.lifecycle.rollover_alias\": \"$ALIAS\"
    }
  }" > /dev/null

echo "== 4. Dos documentos para superar max_docs=1 =="
"${CURL[@]}" -X POST "$ES_URL/$ALIAS/_doc?refresh=true" \
  -H 'Content-Type: application/json' -d '{"n":1}' > /dev/null
"${CURL[@]}" -X POST "$ES_URL/$ALIAS/_doc?refresh=true" \
  -H 'Content-Type: application/json' -d '{"n":2}' > /dev/null

echo "== 5. Esperando el rollover (máximo 4 minutos) =="
for intento in $(seq 1 24); do
  codigo="$("${CURL[@]}" -o /dev/null -w '%{http_code}' "$ES_URL/enginex-ilmtest-000002" 2>/dev/null || true)"
  if [[ "$codigo" == "200" ]]; then
    echo "Rollover completado en el intento $intento."
    break
  fi
  echo "  intento $intento: aún no hay enginex-ilmtest-000002"
  sleep 10
done

echo
echo "== 6. _ilm/explain de los dos índices =="
"${CURL[@]}" "$ES_URL/enginex-ilmtest-*/_ilm/explain?pretty" || true
echo
echo "== 7. _cat/aliases =="
"${CURL[@]}" "$ES_URL/_cat/aliases/$ALIAS?v" || true
