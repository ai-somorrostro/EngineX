#!/usr/bin/env bash
# Copia la CA generada por el servicio create-certs a certs/ca.crt para que la
# API y la web (que corren fuera de Docker) puedan verificar el certificado.
#
# Uso:
#   bash scripts/plataforma/copiar_ca.sh
set -euo pipefail

RAIZ="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
COMPOSE_FILE_ACTUAL="${COMPOSE_FILE:-$RAIZ/docker-compose.yml}"
if [[ "$COMPOSE_FILE_ACTUAL" != /* ]]; then
  COMPOSE_FILE_ACTUAL="$RAIZ/$COMPOSE_FILE_ACTUAL"
fi
COMPOSE=(docker compose -f "$COMPOSE_FILE_ACTUAL")

mkdir -p "$RAIZ/certs"

echo "Asegurando que la CA existe..."
"${COMPOSE[@]}" up --no-deps create-certs > /dev/null

"${COMPOSE[@]}" run --rm --no-deps -T --entrypoint cat create-certs \
  /usr/share/elasticsearch/config/certs/ca/ca.crt > "$RAIZ/certs/ca.crt"

echo "CA copiada en $RAIZ/certs/ca.crt"
openssl x509 -in "$RAIZ/certs/ca.crt" -noout -subject
