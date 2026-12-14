#!/usr/bin/env bash
# Copia la CA generada por el servicio create-certs a certs/ca.crt para que la
# API y la web (que corren fuera de Docker) puedan verificar el certificado.
#
# Uso:
#   bash scripts/plataforma/copiar_ca.sh
set -euo pipefail

RAIZ="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
COMPOSE=(docker compose -f "$RAIZ/docker-compose.yml")

mkdir -p "$RAIZ/certs"

echo "Asegurando que la CA existe..."
"${COMPOSE[@]}" up --no-deps create-certs > /dev/null

"${COMPOSE[@]}" run --rm --no-deps -T --entrypoint cat create-certs \
  /usr/share/elasticsearch/config/certs/ca/ca.crt > "$RAIZ/certs/ca.crt"

echo "CA copiada en $RAIZ/certs/ca.crt"
openssl x509 -in "$RAIZ/certs/ca.crt" -noout -subject
