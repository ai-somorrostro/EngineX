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

1. Descarga y descomprime Metricbeat 9.5.5:

   ```sh
   curl -O https://artifacts.elastic.co/downloads/beats/metricbeat/metricbeat-9.5.5-linux-x86_64.tar.gz
   tar xzf metricbeat-9.5.5-linux-x86_64.tar.gz
   sudo mv metricbeat-9.5.5-linux-x86_64 /opt/metricbeat
   ```

2. Copia la configuración y los módulos:

   ```sh
   sudo cp config/elk/metricbeat/metricbeat.yml /opt/metricbeat/
   sudo cp -r config/elk/metricbeat/modules.d /opt/metricbeat/
   sudo mkdir -p /etc/metricbeat/certs
   sudo cp certs/ca.crt /etc/metricbeat/certs/ca.crt
   sudo chown -R root:root /opt/metricbeat/modules.d /etc/metricbeat/certs
   ```

3. Crea `/etc/systemd/system/metricbeat.service`:

   ```ini
   [Unit]
   Description=Metricbeat
   After=network.target

   [Service]
   Environment=VM_NAME=vm-erlaitz
   Environment='ES_HOSTS=["https://10.0.0.11:9200","https://10.0.0.12:9200","https://10.0.0.13:9200"]'
   Environment=KIBANA_HOST=http://10.0.0.13:5601
   Environment='KIBANA_HOSTS=["http://10.0.0.13:5601"]'
   Environment='LOGSTASH_HOSTS=["http://10.0.0.13:9600"]'
   Environment=ES_CA_CERT=/etc/metricbeat/certs/ca.crt
   Environment=METRICBEAT_API_KEY=<id:api_key>
   Environment=ES_SSL_VERIFICATION=full
   ExecStart=/opt/metricbeat/metricbeat -e -c /opt/metricbeat/metricbeat.yml
   Restart=always
   User=root

   [Install]
   WantedBy=multi-user.target
   ```

4. Ajusta la zona horaria y comprueba la configuración:

   ```sh
   sudo /opt/metricbeat/metricbeat test config -c /opt/metricbeat/metricbeat.yml
   sudo /opt/metricbeat/metricbeat test output -c /opt/metricbeat/metricbeat.yml
   ```

5. Para leer los procesos del sistema hacen falta capacidades:

   ```sh
   sudo setcap cap_sys_ptrace,cap_dac_read_search=+ep /opt/metricbeat/metricbeat
   ```

6. Arranca el servicio:

   ```sh
   sudo systemctl daemon-reload
   sudo systemctl enable --now metricbeat
   sudo systemctl status metricbeat
   ```

## `setup -e`: la única excepción

El primer arranque necesita crear la plantilla y la política de ILM de
`metricbeat-*` y el pipeline de ingesta. Eso requiere privilegios de
administración que la API key de Metricbeat **no** tiene a propósito. Por eso se
ejecuta una sola vez, con `elastic`:

```sh
sudo /opt/metricbeat/metricbeat setup -e \
  -E output.elasticsearch.hosts='["https://10.0.0.11:9200"]' \
  -E output.elasticsearch.username=elastic \
  -E output.elasticsearch.password='<contraseña de elastic>' \
  -E output.elasticsearch.ssl.certificate_authorities='["/etc/metricbeat/certs/ca.crt"]'
```

Después se arranca el servicio con `METRICBEAT_API_KEY`. No hay que repetir
`setup` en cada arranque.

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
