#!/usr/bin/env bash
# Comprueba los privilegios de cada clave sin modificar los índices.
set -euo pipefail

RAIZ="$(cd -- "$(dirname -- "$0")/../.." && pwd)"
for fichero in "$RAIZ/.env" "$RAIZ/.env.api-keys"; do
  if [[ -f "$fichero" ]]; then
    set -a
    source "$fichero"
    set +a
  fi
done
ES_URL="${ES_URL:-https://127.0.0.1:9200}"
ES_CA_CERT="${ES_CA_CERT:-$RAIZ/certs/ca.crt}"
CURL=(curl --fail-with-body --silent --show-error --cacert "$ES_CA_CERT"
      -H 'Content-Type: application/json')

echo "Clúster: $ES_URL"
echo "Fecha:   $(date -u +%Y-%m-%dT%H:%M:%SZ)"

comprobar() {
  local variable="$1"
  shift
  local clave="${!variable}"
  if [[ "$clave" == *:* ]]; then
    clave="$(printf '%s' "$clave" | base64 -w0)"
  fi

  local cuerpo respuesta
  cuerpo="$(python3 - "$@" <<'PY'
import json
import sys

print(json.dumps({"index": [
    {"names": [nombre], "privileges": [permiso]}
    for nombre, permiso, esperado in zip(*[iter(sys.argv[1:])] * 3, strict=True)
]}))
PY
)"
  respuesta="$("${CURL[@]}" -H "Authorization: ApiKey $clave" --data-binary "$cuerpo" \
    "$ES_URL/_security/user/_has_privileges")"
  printf '%s\n' "$respuesta" | python3 -c '
import json
import sys

privilegios = json.load(sys.stdin)["index"]
fallos = []
for nombre, permiso, esperado in zip(*[iter(sys.argv[1:])] * 3, strict=True):
    obtenido = privilegios.get(nombre, {}).get(permiso)
    ok = obtenido is (esperado == "sí")
    estado = "OK" if ok else "FALLO"
    print(f"{estado} {nombre} {permiso}: {obtenido}")
    if not ok:
        fallos.append(permiso)
sys.exit(bool(fallos))
' "$@"
}

for variable in ELASTIC_API_KEY LOGSTASH_API_KEY INDEXADOR_API_KEY DEV_API_KEY METRICBEAT_API_KEY; do
  if [[ -z "${!variable:-}" ]]; then
    echo "ERROR: falta $variable." >&2
    exit 1
  fi
done

echo '== Desarrolladores =='
comprobar DEV_API_KEY enginex-manuales read sí enginex-historial create_doc no
echo '== Asistente =='
comprobar ELASTIC_API_KEY enginex-manuales read sí enginex-catalogo read sí \
  enginex-historial create_doc sí enginex-historial-000001 read sí enginex-historial delete no \
  enginex-historial-chats write sí enginex-manuales index no enginex-evaluacion-audi read no
echo '== Logstash =='
comprobar LOGSTASH_API_KEY enginex-catalogo index sí enginex-documents index sí \
  enginex-scraping-logs-prueba index sí enginex-scraping-errores-prueba index sí enginex-historial read no
echo '== Indexador =='
comprobar INDEXADOR_API_KEY enginex-manuales read sí enginex-manuales write sí \
  enginex-manuales maintenance sí enginex-manuales delete_index no \
  enginex-historial read no enginex-evaluacion-audi write sí
echo '== Metricbeat =='
comprobar METRICBEAT_API_KEY metricbeat-prueba create_doc sí enginex-manuales read no
echo 'Resultado: todos los permisos coinciden.'
