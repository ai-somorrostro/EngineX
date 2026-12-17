# Metricbeat: métricas de las VMs y del stack

Metricbeat 9.5.5 recoge CPU, memoria, disco y red de cada máquina, las métricas
de los tres nodos de Elasticsearch y las de Kibana y Logstash. Todo se envía a
los índices de monitoring de Elasticsearch (`metricbeat-*`).

## Ficheros

```text
config/elk/metricbeat/
├── metricbeat.yml              # configuración común
└── modules.d/
    ├── system.yml              # CPU, memoria, disco y red
    ├── elasticsearch-xpack.yml # nodos del clúster
    ├── kibana-xpack.yml        # Kibana
    └── logstash-xpack.yml      # Logstash
```

En Metricbeat 9.5.5 no existe un módulo llamado literalmente
`elasticsearch-xpack`: se usa el módulo `elasticsearch` con
`xpack.enabled: true`. Lo mismo pasa con `kibana` y `logstash`. Los nombres de
los ficheros se mantienen para que coincidan con el plan y con la idea de
"módulo de monitoring".

## Variables de entorno

| Variable | Ejemplo | Uso |
| --- | --- | --- |
| `VM_NAME` | `vm-erlaitz` | aparece como `host.name` |
| `ES_HOSTS` | `["https://10.0.0.11:9200","https://10.0.0.12:9200"]` | nodos de Elasticsearch |
| `KIBANA_HOST` | `http://10.0.0.13:5601` | `setup.kibana` |
| `KIBANA_HOSTS` | `["http://10.0.0.13:5601"]` | módulo de Kibana |
| `LOGSTASH_HOSTS` | `["http://10.0.0.13:9600"]` | módulo de Logstash |
| `ES_CA_CERT` | `/etc/metricbeat/certs/ca.crt` | CA del clúster |
| `METRICBEAT_API_KEY` | `<id>:<api_key>` | API key de `crear_api_keys.sh` |
| `ES_SSL_VERIFICATION` | `full` | verificación TLS |

`ES_HOSTS`, `KIBANA_HOSTS` y `LOGSTASH_HOSTS` se escriben como listas YAML. Si
no se definen, se usan los nombres del stack Docker (`first-node`, `kibana`,
`logstash`).

## Permisos

El rol `enginex-metricbeat` tiene:

- `cluster: monitor`, `read_ilm`, `read_pipeline`;
- `monitor` y `view_index_metadata` sobre `enginex-*`: solo estadísticas y
  metadatos, **no** puede leer documentos;
- `auto_configure`, `create_doc` y `view_index_metadata` en `metricbeat-*` y
  `.monitoring-*`.

`monitor` sobre los índices es necesario para que el módulo de Elasticsearch
consulte `/_stats`; sin él, el módulo no puede recoger las métricas de los
índices.

## Docker local

El servicio `metricbeat` de `docker-compose.yml` monta esta configuración, el
volumen `certs` y los directorios del host. Arranca con el resto del stack:

```sh
docker compose up -d metricbeat
docker compose logs -f metricbeat
```

Mientras no se hayan generado las claves, `METRICBEAT_API_KEY` está vacía y el
clúster con seguridad responderá `401`. Es el comportamiento esperado hasta
ejecutar el paso 3.

## Instalación en una VM

Haz lo siguiente en cada uno de los hosts `node-1`, `node-2` y `node-3`
una vez que exista acceso al clúster TLS:

1. Instala el paquete oficial de Metricbeat 9.5.5 para la arquitectura de la VM.
   En Ubuntu AMD64:

   ```sh
   curl -fLO https://artifacts.elastic.co/downloads/beats/metricbeat/metricbeat-9.5.5-amd64.deb
   curl -fLO https://artifacts.elastic.co/downloads/beats/metricbeat/metricbeat-9.5.5-amd64.deb.sha512
   sha512sum -c metricbeat-9.5.5-amd64.deb.sha512
   sudo dpkg -i metricbeat-9.5.5-amd64.deb
   ```

2. Copia la CA pública desde `certs-distribuido/ca/ca.crt` y la configuración
   del repositorio. Estos comandos se ejecutan desde un directorio con dichos
   archivos. Ajusta las rutas si se han copiado a otro directorio:

   ```sh
   sudo install -D -m 0644 certs-distribuido/ca/ca.crt /etc/metricbeat/certs/ca.crt
   sudo install -m 0640 config/elk/metricbeat/metricbeat-vm.yml /etc/metricbeat/metricbeat.yml
   ```

3. Crea `/etc/metricbeat/enginex.env` con `sudoedit`. Usa el nombre local
   y las tres IPs reales. Añade la clave solo en el keystore:

   ```ini
   VM_NAME=node-1
   ES_HOSTS='["https://10.0.0.11:9200","https://10.0.0.12:9200","https://10.0.0.13:9200"]'
   ```

   ```sh
   sudo chmod 0600 /etc/metricbeat/enginex.env
   sudo metricbeat keystore create
   sudo metricbeat keystore add METRICBEAT_API_KEY
   ```

   Si el keystore ya existe, conserva su contenido y ejecuta solo el segundo
   comando para añadir la clave. Cuando la pida, pega el valor local de
   `METRICBEAT_API_KEY` en formato `id:api_key`.

4. Ejecuta `sudo systemctl edit metricbeat` y añade el siguiente bloque.

   ```ini
   [Service]
   EnvironmentFile=/etc/metricbeat/enginex.env
   ```

5. Desde una sola VM prepara la plantilla y la política de Metricbeat con una
   clave temporal de administración. La clave limitada de escritura no debe
   ejecutar este paso. Tras cargar los activos de índice, verifica la
   configuración y activa el servicio en las tres VMs:

   ```sh
   sudo bash -c 'set -a; source /etc/metricbeat/enginex.env; metricbeat test config && metricbeat test output'
   sudo systemctl daemon-reload
   sudo systemctl enable --now metricbeat
   sudo journalctl -u metricbeat -n 40 --no-pager
   ```

## Carga inicial de activos de índice

Ejecuta este bloque una sola vez, antes de arrancar la recopilación. Sustituye
la entrada solicitada por una clave temporal con permisos para gestionar la
plantilla y el ciclo de vida de Metricbeat. La clave del servicio queda
almacenada en el keystore y se usa en los arranques normales.

```sh
sudo bash -c '
  set -a
  source /etc/metricbeat/enginex.env
  read -rsp "API key temporal de administración (id:api_key): " ENGINEX_SETUP_KEY
  printf "\n"
  metricbeat setup --index-management \
    -E "output.elasticsearch.api_key=$ENGINEX_SETUP_KEY" \
    -E setup.template.enabled=true -E setup.ilm.check_exists=true
'
```

## Comprobación

Con `DEV_API_KEY` (solo lectura) o con `elastic`:

```sh
curl --cacert certs/ca.crt -H "Authorization: ApiKey $(printf '%s' "$DEV_API_KEY" | base64)" \
  -X POST "https://127.0.0.1:9200/metricbeat-*/_search" \
  -H 'Content-Type: application/json' -d '{
    "size": 0,
    "aggs": {
      "por_maquina": {
        "terms": { "field": "host.name", "size": 10 }
      }
    }
  }'
```

Deben aparecer las tres VMs (o `docker-local` en el stack local). También se
puede mirar en Kibana → Stack Monitoring.

## Limitación conocida de Kibana

En el stack local con seguridad desactivada, `GET /api/status` de Kibana
devuelve solo `{"status":{"overall":{"level":"available"}}}`. El módulo de
Metricbeat espera `version.number` y registra
`ERROR passed version is not semver`. El módulo está preparado y se prueba en
la VM de Kibana con seguridad activada; si esa versión de Kibana tampoco
expone el campo, se desactiva renombrando
`config/elk/metricbeat/modules.d/kibana-xpack.yml` a `.disabled` y se documenta.
El resto de módulos (sistema, Elasticsearch y Logstash) no se ven afectados.

## Evidencias

En `docs/plataforma/evidencias/47/`:

- `test-config.txt`: `metricbeat test config` → `Config OK`.
- `test-output.txt`: conexión real al clúster local.
- `test-system.txt`, `test-elasticsearch.txt`, `test-logstash.txt`: un evento
  real de cada módulo.
