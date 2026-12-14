# Problemas habituales

## Elasticsearch

### El contenedor sale con código 137

Es `SIGKILL`, casi siempre por falta de memoria. Los tres nodos usan
`ES_JAVA_OPTS=-Xms1g -Xmx1g` y necesitan además memoria para el sistema de
ficheros y los buffers. Comprueba `docker stats` y la memoria de Docker Desktop
o del host. Si el host tiene poca RAM, baja el heap de los tres nodos a 512 MB
solo para desarrollo.

### `max virtual memory areas vm.max_map_count [65530] is too low`

```sh
sudo sysctl -w vm.max_map_count=262144
```

Para que persista, añade `vm.max_map_count=262144` a
`/etc/sysctl.d/99-elastic.conf`.

### Un nodo no entra al clúster

1. `docker compose logs <nodo>`: busca errores de certificado, DNS o
   `master_not_discovered_exception`.
2. Comprueba que los tres nombres (`first-node`, `second-node`, `third-node`)
   resuelven dentro de la red de Compose.
3. `cluster.initial_master_nodes` solo debe usarse en el **primer** arranque de
   un clúster nuevo. Si cambias los datos o los volúmenes, quita esa línea y
   arranca los nodos que ya tienen datos.
4. Si el nodo tiene un volumen de un clúster anterior, bórralo solo si estás
   seguro: `docker compose down` y elimina el volumen
   `elasticsearch9_<nodo>_data`.

### `security_exception` o `401`

- Logstash y Metricbeat esperan `id:api_key` sin codificar.
- La cabecera HTTP y el cliente Python esperan la clave **codificada** en
  `ELASTIC_API_KEY`.
- Si acabas de regenerar las claves, reinicia el servicio: las antiguas se
  invalidan.

### El certificado no valida

- El certificado debe incluir el nombre que se usa para conectar
  (`first-node`, `second-node`, `third-node` o la IP de la VM) en los SAN.
- El cliente debe usar `certs/ca.crt` como CA, no el certificado del nodo.
- No mezcles certificados generados para otro clúster: la CA cambia.

## Logstash

### El mismo fichero se lee dos veces o no se lee

El input `file` guarda la posición en un sincedb. Está en el volumen
`logstash_data`:

```sh
docker compose exec logstash find /usr/share/logstash/data -name 'sincedb*'
```

Para reprocesar desde el principio, para Logstash y borra el sincedb de ese
fichero; al arrancar volverá a leerlo. No borres todos los sincedb si no quieres
duplicar documentos.

### Las líneas van a `enginex-scraping-errores-*`

El grok no ha reconocido el formato. Revisa `message` y `tags` en el índice de
errores. El pipeline acepta el formato acordado
(`2026-12-10T10:32:01+01:00 INFO scrapermazda anio=2025 ...`) y el que escribe
el scraper actual. Si cambia el formato, actualiza
`config/elk/logstash/pipelines/enginex-scraping-logs/020-filter-grok.conf`.

### Logstash no arranca: `pipelines.yml` o `api_key`

- `pipelines.yml` debe apuntar a las tres carpetas y montarse en
  `/usr/share/logstash/config/pipelines.yml`.
- Si `LOGSTASH_API_KEY` está vacía, el output falla con `401`. Genera las claves
  y reinicia el contenedor.

## ILM

### La política no rota

```sh
curl --cacert certs/ca/ca.crt -u "elastic:$ELASTIC_PASSWORD" \
  "https://127.0.0.1:9200/enginex-historial/_ilm/explain?pretty"
```

Debe aparecer `managed: true`, la política correcta y el alias de escritura. Si
`managed` es `false`, la plantilla no se aplicó al índice; si el alias no tiene
`is_write_index: true`, el rollover falla.

La comprobación de ILM se ejecuta cada 10 minutos por defecto. Para probar con
tiempos cortos usa `scripts/plataforma/probar_ilm.sh`, que baja
`indices.lifecycle.poll_interval` a 1 minuto y lo restaura al terminar.

### El historial se actualiza por id

`enginex-historial-chats` se actualiza por `_id` y **no** lleva rollover.
Solo `enginex-historial` (preguntas) es un alias con rollover, porque la API
solo añade documentos.

## Kibana

### `Kibana server is not ready yet`

Kibana espera a `setup` y a los tres nodos. Mira `docker compose logs kibana`.
Si el clúster está en `red`, Kibana no arranca.

### Los paneles muestran `[index_not_found_exception]`

Falta el data view o el índice. Ejecuta `crear_data_views.sh` y comprueba que
los índices existen con `_cat/indices`. El data view de historial debe ser
`enginex-historial*`, no el índice de prueba antiguo.

### No se pueden crear reglas de alerta (HTTP 500)

Kibana necesita una clave de cifrado permanente:

```sh
curl -s http://127.0.0.1:5601/api/alerting/_health
```

Si `has_permanent_encryption_key` es `false`, define
`XPACK_ENCRYPTEDSAVEDOBJECTS_ENCRYPTIONKEY` y reinicia Kibana. Sin ella no se
pueden guardar reglas ni conectores.

### La alerta no se dispara

- Comprueba que la regla está `enabled` y en estado `active` o `ok`.
- Revisa la ventana temporal y el filtro (`metricset.name: cpu`).
- Comprueba que llegan datos: `GET metricbeat-*/_search` con `host.name`.
- Si el conector de índice falla, mira `enginex-alertas` y los logs de Kibana.

## API del asistente

### `401` al consultar Elasticsearch

La API debe usar `ELASTIC_API_KEY` codificada y `ELASTIC_CA_CERT` apuntando a
`certs/ca.crt`. Si tiene `ELASTIC_URL` en `http://`, cámbialo a `https://`.

### `certificate verify failed`

El cliente Python no está usando la CA. Define `ELASTIC_CA_CERT` o pasa
`ca_certs` al cliente. No desactives la verificación en producción.
