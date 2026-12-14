# Alertas

## Conector

Las alertas escriben en el índice `enginex-alertas` mediante el conector de
índice de Kibana (`EngineX - Alertas`). El documento incluye `@timestamp`,
`rule.id`, `rule.name`, el grupo que se ha cumplido y el mensaje.

```sh
bash scripts/plataforma/crear_alertas.sh
```

El script comprueba primero `/api/alerting/_health`. Si
`has_permanent_encryption_key` es `false`, se detiene: sin la clave de cifrado
de saved objects, Kibana devuelve HTTP 500 al crear reglas y conectores. Esa
clave se define en `.env` como `XPACK_ENCRYPTEDSAVEDOBJECTS_ENCRYPTIONKEY` y la
pasa `docker-compose.yml` a Kibana.

## Reglas

| Regla | Índice | Agregación | Condición | Agrupación |
| --- | --- | --- | --- | --- |
| EngineX - CPU alta | `metricbeat-*` | media de `system.cpu.total.pct` | `> 0,80` durante 5 min | `host.name` |
| EngineX - Disco lleno | `metricbeat-*` | media de `system.filesystem.used.pct` | `> 0,85` durante 5 min | `host.name` |
| EngineX - Sin logs de scraping | `enginex-scraping-logs-*` | count | `< 1` en 24 h | todo |

Las reglas se evalúan cada minuto y notifican en cada cambio de estado
(`onActiveAlert`). El mensaje se escribe en `enginex-alertas`.

### La regla de "menos de 3 nodos"

`.index-threshold` no tiene una agregación de cardinalidad, así que no puede
contar nodos distintos. Alternativas:

- una regla `.es-query` con una consulta de agregación `cardinality` sobre
  `elasticsearch.node.name`;
- una alerta de Elasticsearch Watcher que consulte `_cluster/health` y
  compruebe `number_of_nodes < 3`;
- una comprobación externa (script o Prefect) que llame a `_cluster/health`.

Se deja documentada, no creada, para no fingir una regla que no mide lo que
dice.

## Probar la alerta de CPU

Cuando las VMs estén disponibles y Metricbeat esté enviando datos:

```sh
sudo apt install stress-ng
stress-ng --cpu 0 --timeout 400s
```

Durante esos 400 segundos la media de CPU de esa VM supera el 80 %. La regla
pasa a `active` en la siguiente evaluación (hasta 5 minutos de ventana) y
escribe un documento en `enginex-alertas`. Captura:

```sh
curl --cacert certs/ca/ca.crt -u elastic \
  "https://127.0.0.1:9200/enginex-alertas/_search?pretty&size=5&sort=@timestamp:desc"
```

y la pantalla **Stack Management → Alerts and Insights → Rules** con la regla
en estado `active`.

## Estado actual

En el stack local la seguridad está desactivada y
`has_permanent_encryption_key` es `false`. Por eso:

- `crear_alertas.sh` termina con un mensaje claro y no crea nada;
- la evidencia real de la alerta disparada queda pendiente de activar el paso 2
  y de disponer de las VMs.

No se ha inventado ninguna captura ni ningún documento de alerta.
