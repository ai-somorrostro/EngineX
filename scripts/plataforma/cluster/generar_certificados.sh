#!/usr/bin/env bash
# Genera la CA y los certificados de los tres nodos distribuidos con las IPs
# reales de las VMs en los SAN.
#
# Uso:
#   bash scripts/plataforma/cluster/generar_certificados.sh
#
# Requisitos:
#   - Docker con permiso para ejecutar contenedores.
#   - .env con NODE1_IP, NODE2_IP y NODE3_IP rellenos.
#
# Salida (ignorada por git):
#   certs-distribuido/ca/ca.crt
#   certs-distribuido/ca/ca.key
#   certs-distribuido/node-{1,2,3}/node-{1,2,3}.crt
#   certs-distribuido/node-{1,2,3}/node-{1,2,3}.key
#
# El fichero ca.key es la clave privada de la CA: no se copia a las VMs ni se
# versiona. Guarda certs-distribuido/ en un sitio seguro y bórralo cuando ya
# estén copiados los certificados.
set -euo pipefail

RAIZ="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)"
if [[ -f "$RAIZ/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$RAIZ/.env"
  set +a
fi

: "${NODE1_IP:?Define NODE1_IP en .env con la IP de la VM 1}"
: "${NODE2_IP:?Define NODE2_IP en .env con la IP de la VM 2}"
: "${NODE3_IP:?Define NODE3_IP en .env con la IP de la VM 3}"

SALIDA="${CERTS_DISTRIBUIDO:-$RAIZ/certs-distribuido}"
IMAGEN="${ES_IMAGEN:-docker.elastic.co/elasticsearch/elasticsearch:9.5.5}"

if ! command -v docker > /dev/null 2>&1; then
  echo "ERROR: no encuentro docker en el PATH." >&2
  exit 1
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

cat > "$TMP/instances.yml" <<YAML
instances:
  - name: node-1
    dns: [node-1, localhost]
    ip: ["$NODE1_IP"]
  - name: node-2
    dns: [node-2, localhost]
    ip: ["$NODE2_IP"]
  - name: node-3
    dns: [node-3, localhost]
    ip: ["$NODE3_IP"]
YAML

mkdir -p "$SALIDA"

echo "Generando CA y certificados para $NODE1_IP, $NODE2_IP y $NODE3_IP..."
docker run --rm --user root \
  -e HOST_UID="$(id -u)" -e HOST_GID="$(id -g)" \
  -v "$SALIDA:/certs" \
  -v "$TMP:/instancias:ro" \
  "$IMAGEN" \
  bash -c '
    set -e
    if [ ! -f /certs/ca/ca.crt ]; then
      echo "CA nueva"
      /usr/share/elasticsearch/bin/elasticsearch-certutil ca --silent --pem --out /certs/ca.zip
      cd /certs && unzip -q ca.zip && rm ca.zip
    else
      echo "CA existente: se reutiliza"
    fi
    if [ ! -f /certs/node-1/node-1.crt ]; then
      echo "Certificados de los tres nodos"
      /usr/share/elasticsearch/bin/elasticsearch-certutil cert --silent --pem \
        --in /instancias/instances.yml \
        --out /certs/certs.zip \
        --ca-cert /certs/ca/ca.crt \
        --ca-key /certs/ca/ca.key
      cd /certs && unzip -q certs.zip && rm certs.zip
    else
      echo "Certificados existentes: se reutilizan"
    fi
    chown -R "$HOST_UID:$HOST_GID" /certs
  '

echo
echo "Certificados generados en $SALIDA"
for i in 1 2 3; do
  nodo="node-$i"
  variable="NODE${i}_IP"
  if ! openssl x509 -in "$SALIDA/$nodo/$nodo.crt" -noout -checkip "${!variable}"; then
    echo "El certificado de $nodo no corresponde a ${!variable}. Genera en otro directorio con CERTS_DISTRIBUIDO." >&2
    exit 1
  fi
  echo "== $nodo =="
  openssl x509 -in "$SALIDA/$nodo/$nodo.crt" -noout -subject -ext subjectAltName
done

echo
echo "Copia cada carpeta a su VM y la CA a las tres, dentro de"
echo "\$ES_HOME/config/certs/. Consulta docs/plataforma/cluster-instalacion.md."
echo
echo "Para Kibana, añade a .env la lista de hosts:"
printf "ES_HOSTS='[\"https://%s:9200\",\"https://%s:9200\",\"https://%s:9200\"]'\n" \
  "$NODE1_IP" "$NODE2_IP" "$NODE3_IP"
