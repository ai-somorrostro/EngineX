# Roles, usuarios y API keys

Las credenciales de servicio se crean con:

```sh
bash scripts/plataforma/crear_api_keys.sh
```

El script necesita que la seguridad esté activada (paso 2), que `certs/ca.crt`
exista y que `ELASTIC_PASSWORD` esté en `.env`. Es **idempotente**: antes de
crear una clave con un nombre, invalida las anteriores con ese mismo nombre.

Todo lo que genera se guarda en `.env.api-keys` con permisos `600`. Ese fichero
está ignorado por git y **nunca** debe copiarse al repositorio ni a un mensaje.

## Roles

| Rol | Para qué | Permisos |
| --- | --- | --- |
| `enginex-logstash` | Entrada de documentos y logs | `monitor` + escritura en `enginex-documents*`, `enginex-catalogo*`, `enginex-scraping-logs*` y `enginex-scraping-errores*` |
| `enginex-asistente` | API del asistente | Lectura de `enginex-manuales*` y `enginex-catalogo*`; creación y lectura de preguntas; lectura y escritura de conversaciones |
| `enginex-indexador` | Indexado de manuales y evaluación | Lectura, escritura y refresco en `enginex-manuales*`; escritura en `enginex-evaluacion-*` |
| `enginex-desarrolladores` | Consultas y Kibana en desarrollo | Lectura de `enginex-*` |
| `enginex-metricbeat` | Métricas del sistema | `monitor`, `read_ilm`, `read_pipeline` + `monitor`/`view_index_metadata` en `enginex-*` (solo estadísticas, no documentos) + escritura en `metricbeat-*` y `.monitoring-*` |

Los descriptores están en `config/elk/elasticsearch/seguridad/roles/`. El script
los envía a `PUT /_security/role/<nombre>` y usa el mismo JSON como
`role_descriptors` de la API key, de modo que la clave tiene exactamente los
permisos del rol.

## Usuarios

| Usuario | Rol | Uso |
| --- | --- | --- |
| `enginex_logstash` | `enginex-logstash` | Alternativa a la API key en Logstash |
| `enginex_asistente` | `enginex-asistente` | Alternativa a la API key en la API |
| `enginex_indexador` | `enginex-indexador` | Scripts de indexado |
| `enginex_metricbeat` | `enginex-metricbeat` | Alternativa a la API key en Metricbeat |
| `enginex_dev` | `enginex-desarrolladores` | Entrada en Kibana para el equipo |

Las contraseñas se generan con `openssl rand` y se guardan en `.env.api-keys`.
No se muestran por pantalla.

## Variables que produce

```sh
LOGSTASH_API_KEY=<id>:<api_key>
ELASTIC_API_KEY=<id>:<api_key> codificada en base64
INDEXADOR_API_KEY=<id>:<api_key>
DEV_API_KEY=<id>:<api_key>
METRICBEAT_API_KEY=<id>:<api_key>
ENGINEX_DEV_PASSWORD=<contraseña de enginex_dev>
```

`ELASTIC_API_KEY` se guarda ya codificada porque el código de Mikel la envía
tal cual en `Authorization: ApiKey <encoded>`. Logstash y Metricbeat esperan
`id:api_key` sin codificar.

Copia las que necesites a `.env`. Las que no se usen pueden quedarse solo en
`.env.api-keys`.

## Uso en cada servicio

### Logstash

`docker-compose.plataforma.yml` pasa `LOGSTASH_API_KEY` al contenedor y el output la usa:

```ruby
output {
  elasticsearch {
    hosts => ["https://first-node:9200", "https://second-node:9200", "https://third-node:9200"]
    api_key => "${LOGSTASH_API_KEY}"
    ssl_enabled => true
    ssl_certificate_authorities => ["/usr/share/logstash/config/certs/ca/ca.crt"]
    ...
  }
}
```

### Metricbeat

```yaml
output.elasticsearch:
  hosts: ["https://first-node:9200", "https://second-node:9200", "https://third-node:9200"]
  api_key: "${METRICBEAT_API_KEY}"
  ssl.certificate_authorities: ["/etc/metricbeat/certs/ca.crt"]
```

### API del asistente

```sh
export ELASTIC_URL=https://127.0.0.1:9200
export ELASTIC_API_KEY="$(grep '^ELASTIC_API_KEY=' .env.api-keys | cut -d= -f2-)"
export ELASTIC_CA_CERT=certs/ca.crt
```

### Indexador y consultas
El indexador usa `INDEXADOR_API_KEY` en formato `id:api_key` y `ELASTIC_CA_CERT` en su entorno.
El script de consultas usa `DEV_API_KEY` y `ES_CA_CERT`. En el contenedor de la API,
configura `ELASTIC_API_CERT_DIR` con el directorio de la CA y
`ELASTIC_API_CA_CERT` con su ruta dentro de `/run/enginex-elastic`.

### Kibana

Entra con `elastic` para administrar o con `enginex_dev` / la contraseña de
`.env.api-keys` para consultar. `kibana_system` lo configura el servicio
`setup`, no se toca a mano.

## Comprobación

Ejecuta `bash scripts/plataforma/probar_api_keys.sh` para comprobar los permisos
permitidos y denegados sin escribir datos. La [evidencia con TLS](evidencias/bda-seguimiento/api-keys-tls-aislado.txt)
corresponde a un entorno aislado. Para comprobar una clave de `.env.api-keys`:

```sh
CLAVE="$(grep '^DEV_API_KEY=' .env.api-keys | cut -d= -f2-)"
curl --cacert certs/ca.crt -H "Authorization: ApiKey $(printf '%s' "$CLAVE" | base64)" \
  https://127.0.0.1:9200/_security/_authenticate?pretty
```

Debe devolver el rol `enginex-desarrolladores` y no un error 401.

## Rotación

1. Ejecuta otra vez `bash scripts/plataforma/crear_api_keys.sh`.
2. Copia las claves nuevas a `.env`.
3. Reinicia Logstash, Metricbeat y la API.

El script invalida las claves antiguas con el mismo nombre antes de crear las
nuevas. Las contraseñas de usuario también se regeneran en cada ejecución.

## Revocación

Para invalidar una clave concreta sin regenerar las demás, primero se busca su
`id` y después se borra:

```sh
curl --cacert certs/ca.crt -u elastic \
  "https://127.0.0.1:9200/_security/api_key?name=enginex-logstash&pretty"

curl --cacert certs/ca.crt -u elastic -X DELETE \
  "https://127.0.0.1:9200/_security/api_key" \
  -H 'Content-Type: application/json' \
  -d '{"ids":["<id>"]}'
```

El nombre de la clave es el del servicio (`enginex-logstash`, `enginex-asistente`,
`enginex-indexador`, `enginex-desarrolladores`, `enginex-metricbeat`). Tras
revocarla, el servicio afectado empieza a recibir `401`; hay que generar una
nueva con `crear_api_keys.sh` y reiniciarlo.

También se puede revocar un usuario completo:

```sh
curl --cacert certs/ca.crt -u elastic -X DELETE \
  "https://127.0.0.1:9200/_security/user/enginex_dev"
```

## Prueba de privilegios

`scripts/plataforma/probar_api_keys.sh` comprueba que cada clave solo puede lo
que su rol permite (lectura, escritura y borrado esperados) y deja la salida en
`docs/plataforma/evidencias/42/permisos.txt`. Necesita la seguridad activada y
las claves generadas; si faltan, se detiene sin inventar resultados.

## Seguridad

- `.env` y `.env.api-keys` están en `.gitignore`.
- Las claves no se escriben en logs ni en la salida del script.
- El rol de desarrollo solo lee; para escribir hay que usar el rol concreto.
- No reutilices la clave de `elastic` en servicios.
