#!/usr/bin/env bash
# Crea los roles, los usuarios de servicio y las API keys de EngineX.
#
# Requisitos:
#   - El clúster debe tener la seguridad activada (paso 2) y ser accesible por
#     HTTPS con la CA en certs/ca.crt.
#   - En .env: ELASTIC_PASSWORD y, si no usas el valor por defecto,
#     ES_URL y ES_CA_CERT.
#
# Salida:
#   - Las API keys y las contraseñas de los usuarios se guardan en
#     .env.api-keys (ignorado por git y con permisos 600).
#   - Por pantalla solo se muestran los nombres, nunca las claves.
#
# Uso:
#   bash scripts/plataforma/crear_api_keys.sh
set -euo pipefail

RAIZ="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
ROLES="$RAIZ/config/elk/elasticsearch/seguridad/roles"
SALIDA="$RAIZ/.env.api-keys"

if [[ -f "$RAIZ/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$RAIZ/.env"
  set +a
fi

ES_URL="${ES_URL:-https://127.0.0.1:9200}"
ES_CA_CERT="${ES_CA_CERT:-$RAIZ/certs/ca.crt}"

if [[ -z "${ELASTIC_PASSWORD:-}" ]]; then
  read -r -s -p "Contraseña de elastic: " ELASTIC_PASSWORD
  echo
fi

CURL=(curl -sS --fail-with-body -u "elastic:${ELASTIC_PASSWORD}")
if [[ -f "$ES_CA_CERT" ]]; then
  CURL+=(--cacert "$ES_CA_CERT")
fi

# Comprobación previa: si la seguridad sigue desactivada, este script no sirve.
if ! "${CURL[@]}" "$ES_URL/_security/_authenticate" > /dev/null 2>&1; then
  echo "ERROR: no se puede autenticar en $ES_URL." >&2
  echo "Activa primero la seguridad y TLS (paso 2) y comprueba:" >&2
  echo "  curl --cacert \"$ES_CA_CERT\" -u elastic https://127.0.0.1:9200/_security/_authenticate" >&2
  exit 1
fi

if ! command -v python3 > /dev/null; then
  echo "ERROR: se necesita python3 para leer las respuestas JSON." >&2
  exit 1
fi

if [[ ! -d "$ROLES" ]]; then
  echo "ERROR: no existe $ROLES." >&2
  exit 1
fi

tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT

# Devuelve el cuerpo de un fichero JSON validado.
leer_json() {
  python3 -m json.tool "$1" > /dev/null
  cat "$1"
}

# 1. Roles.
declare -A ROLES_POR_CLAVE=(
  [logstash]="enginex-logstash"
  [asistente]="enginex-asistente"
  [indexador]="enginex-indexador"
  [desarrolladores]="enginex-desarrolladores"
  [metricbeat]="enginex-metricbeat"
)

for fichero in "$ROLES"/*.json; do
  [[ -e "$fichero" ]] || continue
  clave="$(basename "$fichero" .json)"
  nombre="${ROLES_POR_CLAVE[$clave]:-enginex-$clave}"
  leer_json "$fichero" > "$tmp"
  codigo="$("${CURL[@]}" -o /dev/null -w '%{http_code}' -X PUT \
    "$ES_URL/_security/role/$nombre" \
    -H 'Content-Type: application/json' --data-binary "@$tmp")"
  if [[ "$codigo" != "200" ]]; then
    echo "ERROR creando el rol $nombre (HTTP $codigo)" >&2
    exit 1
  fi
  echo "OK     rol $nombre"
done

# 2. Usuarios de servicio. Las contraseñas se generan aquí y solo se escriben
#    en .env.api-keys.
generar_password() {
  openssl rand -base64 24 | tr -d '/+=' | cut -c1-24
}

declare -A USUARIOS=(
  [enginex_logstash]="enginex-logstash"
  [enginex_asistente]="enginex-asistente"
  [enginex_indexador]="enginex-indexador"
  [enginex_metricbeat]="enginex-metricbeat"
  [enginex_dev]="enginex-desarrolladores"
)

: > "$SALIDA"
chmod 600 "$SALIDA"
{
  echo "# Generado por scripts/plataforma/crear_api_keys.sh el $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "# No se commitea. Contiene credenciales."
} >> "$SALIDA"

for usuario in "${!USUARIOS[@]}"; do
  rol="${USUARIOS[$usuario]}"
  password="$(generar_password)"
  printf '{"password":"%s","roles":["%s"],"full_name":"Servicio %s"}' \
    "$password" "$rol" "$usuario" > "$tmp"
  codigo="$("${CURL[@]}" -o /dev/null -w '%{http_code}' -X POST \
    "$ES_URL/_security/user/$usuario" \
    -H 'Content-Type: application/json' --data-binary "@$tmp")"
  if [[ "$codigo" != "200" ]]; then
    echo "ERROR creando el usuario $usuario (HTTP $codigo)" >&2
    exit 1
  fi
  printf 'ENGINEX_%s_PASSWORD=%s\n' "${usuario#enginex_}" "$password" >> "$SALIDA"
  echo "OK     usuario $usuario ($rol)"
done

# 3. API keys. Los descriptores de rol se copian de los ficheros de roles para
#    que la clave tenga exactamente los mismos permisos.
crear_api_key() {
  local nombre="$1" fichero_rol="$2" variable="$3" formato="${4:-raw}"

  # Borra claves anteriores con el mismo nombre para que el script sea idempotente.
  ids="$("${CURL[@]}" "$ES_URL/_security/api_key?name=$nombre" 2>/dev/null \
    | python3 -c 'import sys, json
try:
    datos = json.load(sys.stdin)
except Exception:
    datos = {}
print("\n".join(clave["id"] for clave in datos.get("api_keys", [])))' || true)"
  while IFS= read -r id; do
    [[ -z "$id" ]] && continue
    "${CURL[@]}" -X DELETE "$ES_URL/_security/api_key" \
      -H 'Content-Type: application/json' -d "{\"ids\":[\"$id\"]}" > /dev/null
  done <<< "$ids"

  python3 - "$fichero_rol" "$nombre" > "$tmp" <<'PY'
import json
import sys

ruta_rol, nombre = sys.argv[1], sys.argv[2]
with open(ruta_rol, encoding="utf-8") as fichero:
    descriptor = json.load(fichero)
print(json.dumps({
    "name": nombre,
    "role_descriptors": {nombre: descriptor},
    "metadata": {"servicio": nombre, "gestionado_por": "scripts/plataforma/crear_api_keys.sh"},
}, ensure_ascii=False))
PY

  respuesta="$("${CURL[@]}" -X POST "$ES_URL/_security/api_key" \
    -H 'Content-Type: application/json' --data-binary "@$tmp")"
  clave="$(printf '%s' "$respuesta" | python3 -c 'import sys,json
datos=json.load(sys.stdin)
print(datos["id"] + ":" + datos["api_key"])')"
  if [[ "$formato" == "encoded" ]]; then
    clave="$(printf '%s' "$clave" | base64 -w0)"
  fi
  printf '%s=%s\n' "$variable" "$clave" >> "$SALIDA"
  echo "OK     API key $nombre"
}

crear_api_key "enginex-logstash" "$ROLES/logstash.json" "LOGSTASH_API_KEY"
crear_api_key "enginex-asistente" "$ROLES/asistente.json" "ELASTIC_API_KEY" encoded
crear_api_key "enginex-indexador" "$ROLES/indexador.json" "INDEXADOR_API_KEY"
crear_api_key "enginex-desarrolladores" "$ROLES/desarrolladores.json" "DEV_API_KEY"
crear_api_key "enginex-metricbeat" "$ROLES/metricbeat.json" "METRICBEAT_API_KEY"

echo
echo "Hecho. Credenciales guardadas en $SALIDA (permisos 600)."
echo "Copia las variables que necesites a .env y no commitees ninguno de los dos ficheros."
