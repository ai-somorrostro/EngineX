#!/usr/bin/env bash
# Comprueba que cada API key solo puede hacer lo que su rol permite.
#
# Requisitos:
#   - Seguridad y TLS activados (paso 2).
#   - API keys generadas con scripts/plataforma/crear_api_keys.sh.
#   - ELASTIC_PASSWORD y las claves en .env / .env.api-keys.
#
# Uso:
#   bash scripts/plataforma/probar_api_keys.sh
#
# Guarda la salida en docs/plataforma/evidencias/42/permisos.txt si se
# redirige, y devuelve código 1 si alguna comprobación no da lo esperado.
set -euo pipefail

RAIZ="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
for fichero in "$RAIZ/.env" "$RAIZ/.env.api-keys"; do
  if [[ -f "$fichero" ]]; then
    set -a
    # shellcheck disable=SC1090,SC1091
    source "$fichero"
    set +a
  fi
done

ES_URL="${ES_URL:-https://127.0.0.1:9200}"
ES_CA_CERT="${ES_CA_CERT:-$RAIZ/certs/ca.crt}"
CURL=(curl -sS -o /dev/null -w '%{http_code}')
if [[ -f "$ES_CA_CERT" ]]; then
  CURL+=(--cacert "$ES_CA_CERT")
fi

fallos=0
comprobar() {
  local descripcion="$1" esperado="$2" metodo="$3" ruta="$4" clave="$5" datos="${6:-}"
  local cabecera
  if [[ "$clave" == *:* ]]; then
    cabecera="ApiKey $(printf '%s' "$clave" | base64 -w0)"
  else
    cabecera="ApiKey $clave"
  fi

  local args=(-X "$metodo" -H "Authorization: $cabecera")
  if [[ -n "$datos" ]]; then
    args+=(-H 'Content-Type: application/json' --data-binary "$datos")
  fi

  local codigo
  codigo="$("${CURL[@]}" "${args[@]}" "$ES_URL$ruta")"
  if [[ "$codigo" == "$esperado" ]]; then
    printf 'OK     %-58s HTTP %s\n' "$descripcion" "$codigo"
  else
    printf 'FALLO  %-58s esperado %s, obtenido %s\n' "$descripcion" "$esperado" "$codigo"
    fallos=$((fallos + 1))
  fi
}

admin() {
  curl -sS -o /dev/null -u "elastic:${ELASTIC_PASSWORD}" --cacert "$ES_CA_CERT" "$@"
}

if [[ -z "${ELASTIC_PASSWORD:-}" ]]; then
  echo "ERROR: falta ELASTIC_PASSWORD en .env." >&2
  exit 1
fi
for variable in ELASTIC_API_KEY LOGSTASH_API_KEY INDEXADOR_API_KEY DEV_API_KEY METRICBEAT_API_KEY; do
  if [[ -z "${!variable:-}" ]]; then
    echo "ERROR: falta $variable. Ejecuta antes scripts/plataforma/crear_api_keys.sh." >&2
    exit 1
  fi
done

codigo_seguridad="$(curl -sS -o /dev/null -w '%{http_code}' -u "elastic:${ELASTIC_PASSWORD}" \
  --cacert "$ES_CA_CERT" "$ES_URL/_security/_authenticate")"
if [[ "$codigo_seguridad" != "200" ]]; then
  echo "ERROR: la seguridad no está activa (HTTP $codigo_seguridad en /_security/_authenticate)." >&2
  echo "Activa el paso 2 antes de ejecutar esta prueba." >&2
  exit 1
fi

echo "Clúster: $ES_URL"
echo "Fecha:   $(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo

# Documento de prueba que se borra al final.
DOC_HISTORIAL='{"fecha":"2026-01-01T00:00:00Z","pregunta":"prueba de permisos","respuesta":"prueba","estado":"prueba"}'
DOC_CATALOGO='{"make":"MAZDA","model":"PRUEBA DE PERMISOS"}'
DOC_MANUALES='{"make":"mazda","model":"prueba","year":2026,"page":1,"text":"prueba de permisos","document_page":"prueba:1"}'
DOC_DOCUMENTS='{"@timestamp":"2026-01-01T00:00:00Z","title":"prueba de permisos","source":"prueba"}'

limpiar() {
  admin -X DELETE "$ES_URL/enginex-historial/_doc/prueba-permisos-42" || true
  admin -X DELETE "$ES_URL/enginex-catalogo/_doc/prueba-permisos-42" || true
  admin -X DELETE "$ES_URL/enginex-manuales/_doc/prueba-permisos-42" || true
  admin -X DELETE "$ES_URL/enginex-documents/_doc/prueba-permisos-42" || true
  admin -X DELETE "$ES_URL/metricbeat-prueba-42" || true
}
trap limpiar EXIT

echo "== enginex-desarrolladores: solo lectura =="
comprobar "lee enginex-manuales" 200 GET "/enginex-manuales/_count" "$DEV_API_KEY"
comprobar "no puede escribir en enginex-historial" 403 PUT "/enginex-historial/_doc/prueba-permisos-42" "$DEV_API_KEY" "$DOC_HISTORIAL"
comprobar "no puede borrar en enginex-documents" 403 DELETE "/enginex-documents/_doc/prueba-permisos-42" "$DEV_API_KEY"

echo
echo "== enginex-asistente: manuales/catálogo lectura, historial lectura y escritura =="
comprobar "lee enginex-manuales" 200 GET "/enginex-manuales/_count" "$ELASTIC_API_KEY"
comprobar "lee enginex-catalogo" 200 GET "/enginex-catalogo/_count" "$ELASTIC_API_KEY"
comprobar "escribe en enginex-historial" 201 PUT "/enginex-historial/_doc/prueba-permisos-42" "$ELASTIC_API_KEY" "$DOC_HISTORIAL"
comprobar "lee enginex-historial" 200 GET "/enginex-historial/_count" "$ELASTIC_API_KEY"
comprobar "no lee enginex-evaluacion-audi" 403 GET "/enginex-evaluacion-audi/_count" "$ELASTIC_API_KEY"
comprobar "no borra en enginex-historial" 403 DELETE "/enginex-historial/_doc/prueba-permisos-42" "$ELASTIC_API_KEY"

echo
echo "== enginex-logstash: escritura en catálogo, documentos y logs =="
comprobar "escribe en enginex-catalogo" 201 PUT "/enginex-catalogo/_doc/prueba-permisos-42" "$LOGSTASH_API_KEY" "$DOC_CATALOGO"
comprobar "escribe en enginex-documents" 201 PUT "/enginex-documents/_doc/prueba-permisos-42" "$LOGSTASH_API_KEY" "$DOC_DOCUMENTS"
comprobar "no lee enginex-manuales" 403 GET "/enginex-manuales/_count" "$LOGSTASH_API_KEY"

echo
echo "== enginex-indexador: escritura en manuales y evaluación =="
comprobar "escribe en enginex-manuales" 201 PUT "/enginex-manuales/_doc/prueba-permisos-42" "$INDEXADOR_API_KEY" "$DOC_MANUALES"
comprobar "no lee enginex-historial" 403 GET "/enginex-historial/_count" "$INDEXADOR_API_KEY"

echo
echo "== enginex-metricbeat: solo métricas =="
comprobar "escribe en metricbeat-*" 201 PUT "/metricbeat-prueba-42/_doc/prueba-permisos-42" "$METRICBEAT_API_KEY" '{"@timestamp":"2026-01-01T00:00:00Z","prueba":true}'
comprobar "no lee enginex-manuales" 403 GET "/enginex-manuales/_count" "$METRICBEAT_API_KEY"

echo
if [[ "$fallos" -gt 0 ]]; then
  echo "Resultado: $fallos comprobación(es) han fallado."
  exit 1
fi
echo "Resultado: todas las comprobaciones han pasado."
