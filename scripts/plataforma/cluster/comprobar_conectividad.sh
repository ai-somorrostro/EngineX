#!/usr/bin/env bash
# Comprueba la conectividad con los puertos 9200 (HTTP) y 9300 (transporte) de
# las tres VMs del clúster distribuido.
#
# Uso:
#   bash scripts/plataforma/cluster/comprobar_conectividad.sh
#
# Requisitos:
#   - .env con NODE1_IP, NODE2_IP y NODE3_IP.
#   - `nc` (netcat) o, si no está, el soporte /dev/tcp de bash.
#
# Devuelve 0 si los seis puertos responden y 1 si alguno falla.
set -uo pipefail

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

TIEMPO="${TIEMPO_ESPERA:-3}"
FALLOS=0

comprobar() {
  local nodo="$1" ip="$2" puerto="$3"
  if command -v nc > /dev/null 2>&1; then
    if nc -z -w "$TIEMPO" "$ip" "$puerto" > /dev/null 2>&1; then
      printf 'OK     %-8s %-15s %s/tcp\n' "$nodo" "$ip" "$puerto"
      return
    fi
  else
    if timeout "$TIEMPO" bash -c "cat < /dev/null > /dev/tcp/$ip/$puerto" 2>/dev/null; then
      printf 'OK     %-8s %-15s %s/tcp\n' "$nodo" "$ip" "$puerto"
      return
    fi
  fi
  printf 'FALLO  %-8s %-15s %s/tcp\n' "$nodo" "$ip" "$puerto"
  FALLOS=$((FALLOS + 1))
}

echo "Comprobando el clúster distribuido de EngineX"
echo "Fecha UTC: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo

for puerto in 9200 9300; do
  comprobar node-1 "$NODE1_IP" "$puerto"
  comprobar node-2 "$NODE2_IP" "$puerto"
  comprobar node-3 "$NODE3_IP" "$puerto"
done

echo
if (( FALLOS == 0 )); then
  echo "Los seis puertos responden. El clúster puede formar quórum."
  exit 0
fi

cat <<'AYUDA'

Si algún puerto falla:
- en la VM: sudo ufw status y sudo ufw allow 9200,9300/tcp
- comprueba que Elasticsearch está arrancado: sudo systemctl status elasticsearch
- comprueba la IP real: ip -4 a
- comprueba que la VM está en red en puente, no en NAT
AYUDA
exit 1
