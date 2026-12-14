# Despliegue de la plataforma

> El Compose por defecto corresponde al entorno local. Para seguir las instrucciones de la plataforma con TLS, ejecuta desde la raiz:
> `export COMPOSE_FILE=docker-compose.plataforma.yml COMPOSE_PROJECT_NAME=enginex-plataforma`.
> La plataforma usa las variables de `.env.example` y un proyecto con volumenes propios. Usa los puertos en un entorno donde esten libres.

Esta guía arranca Elasticsearch, Logstash y Kibana desde cero usando solo lo que
hay en el repositorio. La versión distribuida en tres VMs se monta aparte:
consulta [cluster.md](cluster.md) para la arquitectura y
[cluster-instalacion.md](cluster-instalacion.md) para instalar cada nodo y
arrancar el perfil `distribuido` de Kibana y Logstash.

## Requisitos

- Docker Compose v2.
- `vm.max_map_count >= 262144` en el host:

  ```sh
  sudo sysctl -w vm.max_map_count=262144
  ```

- Al menos 6 GB de RAM libres para los tres nodos (1 GB de heap cada uno),
  Kibana y Logstash.
- Los puertos 9200–9202, 5601, 8080 y 9600 libres.

## Variables

Crea `.env` en la raíz a partir de `.env.example`. Como mínimo:

```sh
ELASTIC_PASSWORD=<contraseña de elastic>
KIBANA_PASSWORD=<contraseña de kibana_system>
XPACK_ENCRYPTEDSAVEDOBJECTS_ENCRYPTIONKEY=$(openssl rand -hex 32)
XPACK_REPORTING_ENCRYPTIONKEY=$(openssl rand -hex 32)
XPACK_SECURITY_ENCRYPTIONKEY=$(openssl rand -hex 32)
KAFKA_TOPIC_DOCUMENTOS=enginex.documents
```

`.env` está ignorado por git. No subas contraseñas ni claves.

## Arranque

```sh
docker compose up -d create-certs
docker compose up -d first-node second-node third-node
docker compose up -d setup
docker compose up -d kibana logstash metricbeat
```

`create-certs` genera la CA y un certificado por nodo en el volumen `certs`.
`setup` asigna la contraseña de `kibana_system`. Los nodos, Kibana, Logstash y
Metricbeat montan el mismo volumen.

Comprueba:

```sh
docker compose ps
curl --cacert certs/ca.crt -u "elastic:$ELASTIC_PASSWORD" \
  "https://127.0.0.1:9200/_cluster/health?pretty"
```

Debe haber 3 nodos y estado `green`.

## Certificados en el host

```sh
bash scripts/plataforma/copiar_ca.sh
```

Deja `certs/ca.crt` en el host. Ese fichero necesitan la API (`ELASTIC_CA_CERT`)
y los scripts que hablan con HTTPS.

## Plantillas y políticas

```sh
bash scripts/plataforma/cargar_plantillas.sh
```

Carga las políticas ILM, los component templates y las siete plantillas de
índice. Es idempotente. Para cargar solo las políticas:

```sh
bash scripts/plataforma/cargar_ilm.sh
```

## API keys

```sh
bash scripts/plataforma/crear_api_keys.sh
```

Escribe `.env.api-keys` con permisos `600`. Copia a `.env` las variables que
necesiten los servicios:

- `LOGSTASH_API_KEY` (`id:api_key`) para Logstash;
- `METRICBEAT_API_KEY` (`id:api_key`) para Metricbeat;
- `ELASTIC_API_KEY` (ya codificada) para la API del asistente;
- `INDEXADOR_API_KEY` para el indexador de manuales;
- `DEV_API_KEY` para consultas y Kibana.

Después reinicia Logstash, Metricbeat y la API. El detalle está en
`docs/plataforma/api-keys.md`.

## Historial con rollover

Si el historial ya existía como índice, migra una sola vez:

```sh
bash scripts/plataforma/migrar_historial_alias.sh
```

El script compara conteos y solo mueve el alias si coinciden. Si el alias ya
apunta a `enginex-historial-000001`, no hace nada. Detalle en
`docs/plataforma/ilm.md`.

## Catálogo y logs

El pipeline `enginex-carga-inicial` lee `data/csv/mazda-catalogo.csv` y escribe
en `enginex-catalogo`. El pipeline `enginex-scraping-logs` lee
`data/logs/scraper/scraper.log` y escribe en el índice diario
`enginex-scraping-logs-YYYY.MM.dd`; las líneas que no cumplen el patrón van a
`enginex-scraping-errores-YYYY.MM.dd`.

```sh
docker compose logs -f logstash
curl --cacert certs/ca.crt -u "elastic:$ELASTIC_PASSWORD" \
  "https://127.0.0.1:9200/_cat/indices/enginex-*?v"
```

Los sincedb viven en el volumen `logstash_data`; no se pierden al recrear el
contenedor. Para reprocesar un fichero desde cero hay que borrar su sincedb
(ver `docs/plataforma/problemas.md`).

## Kibana

```sh
bash scripts/plataforma/crear_data_views.sh
python3 scripts/plataforma/crear_dashboards.py
```

Crea los data views y los tres dashboards `[ENGINEX]`. Para exportarlos:

```sh
bash scripts/plataforma/exportar_kibana.sh
```

Entra en `http://127.0.0.1:5601` con `elastic` o con `enginex_dev` y la
contraseña de `.env.api-keys`.

## Verificación final

```sh
curl --cacert certs/ca.crt -u "elastic:$ELASTIC_PASSWORD" \
  "https://127.0.0.1:9200/_cluster/health?pretty"
curl --cacert certs/ca.crt -u "elastic:$ELASTIC_PASSWORD" \
  "https://127.0.0.1:9200/_cat/indices/enginex-*?v"
curl --cacert certs/ca.crt -u "elastic:$ELASTIC_PASSWORD" \
  "https://127.0.0.1:9200/_ilm/policy?pretty"
```

Y una pregunta normal al chatbot desde la web. Si la API usa
`ELASTIC_API_KEY`, no debe aparecer ningún `401` en sus logs.

## Parada y datos

```sh
docker compose down
```

Sin `-v` conserva los volúmenes. `docker compose down -v` borra los datos de
Elasticsearch, Kafka y PostgreSQL; úsalo solo para empezar de cero.
