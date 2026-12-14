# Kibana: data views, dashboards y exportación

## Data views

Los crea (o actualiza) este script:

```sh
bash scripts/plataforma/crear_data_views.sh
```

| Nombre | Patrón | Campo de tiempo |
| --- | --- | --- |
| EngineX - Catálogo | `enginex-catalogo*` | — |
| EngineX - Logs de scraping | `enginex-scraping-logs-*` | `@timestamp` |
| EngineX - Errores de scraping | `enginex-scraping-errores-*` | `@timestamp` |
| EngineX - Historial de preguntas | `enginex-historial*` | `fecha` |
| EngineX - Conversaciones | `enginex-historial-chats*` | `fecha` |
| EngineX - Métricas | `metricbeat-*` | `@timestamp` |

El script busca por nombre o por patrón y actualiza el data view existente. Eso
es importante para el historial: el data view antiguo apuntaba a
`enginex-historial-prueba-enlaces` y las visualizaciones guardadas lo
referencian por id. Al actualizarlo, los paneles existentes empiezan a leer el
historial real sin recrearlos.

## Dashboards

Los tres dashboards del enunciado se crean con la API de saved objects:

```sh
python3 scripts/plataforma/crear_dashboards.py
```

Es idempotente: los ids se derivan con `uuid5`, así que cada ejecución
sobrescribe los mismos objetos. Crea las visualizaciones Lens y los dashboards:

**[ENGINEX] Datos**

| Panel | Data view | Tipo | Campos |
| --- | --- | --- | --- |
| Vehículos por marca | Catálogo | tabla | `make` + count |
| Vehículos por combustible | Catálogo | tabla | `engineFuelType` + count (filtro `engineFuelType:*`) |
| Potencia media por carrocería | Catálogo | tabla | `bodyType` + media de `enginePowerBhp` (filtro `bodyType:*`) |
| Ejecuciones del scraper por día | Logs de scraping | línea | `date_histogram(@timestamp)` + count |
| Filas y errores por día | Logs de scraping | línea | `date_histogram(@timestamp)` + suma de `filas` y `errores` |
| Errores de scraping por fichero | Errores de scraping | tabla | `fichero` + count |

**[ENGINEX] Operación**

| Panel | Data view | Tipo | Campos |
| --- | --- | --- | --- |
| CPU media por VM | Métricas | tabla | `host.name` + media de `system.cpu.total.pct` (filtro `metricset.name: cpu`) |
| Memoria usada por VM | Métricas | tabla | `host.name` + media de `system.memory.actual.used.pct` |
| Disco usado por VM | Métricas | tabla | `host.name` + media de `system.filesystem.used.pct` |
| Tráfico de red por VM | Métricas | tabla | `host.name` + media de `system.network.in.bytes` |
| Nodos de Elasticsearch | Métricas | tabla | `elasticsearch.node.name` + count (filtro `metricset.name: node_stats`) |

**[ENGINEX] Chatbot**

| Panel | Data view | Tipo | Campos |
| --- | --- | --- | --- |
| Consultas por día | Historial | línea | ya existía; `fecha` + count |
| Consultas por estado | Historial | tarta | ya existía; `estado` |
| Marcas más consultadas | Historial | barras | ya existía; `marca` |
| Modelos más consultados | Historial | barras | ya existía; `modelo` |
| Preguntas más frecuentes | Historial | tabla | ya existía; `pregunta.keyword` |
| Últimas consultas | Historial | tabla | ya existía; `pregunta.keyword` |
| Tiempo medio de respuesta | Historial | métrica | media de `tiempo_respuesta_ms` |
| Percentil 95 de respuesta | Historial | métrica | percentil 95 de `tiempo_respuesta_ms` |

Los seis paneles de chat reutilizan visualizaciones que ya estaban en Kibana.
Al corregir el data view del historial, empiezan a mostrar datos reales.

### Paneles que siguen siendo manuales

El enunciado pide "últimas líneas fallidas". La tabla automática agrupa por
fichero; para ver las líneas concretas:

1. Abre **Discover** con el data view *EngineX - Errores de scraping*.
2. Filtra por `@timestamp` de las últimas 24 horas.
3. Ordena por `@timestamp` descendente y añade las columnas `@timestamp`,
   `message`, `fichero`, `tags`.
4. Guarda la búsqueda como **EngineX - Últimos errores** y añádela al dashboard
   con **Add panel → Saved search**.

## Exportación

```sh
bash scripts/plataforma/exportar_kibana.sh
```

Escribe `config/elk/kibana/saved_objects/enginex-dashboards.ndjson` con los data
views, las visualizaciones y los dashboards. El fichero no contiene secretos.

Cuando la seguridad está desactivada, Kibana rechaza exportar `alerting_rule` y
`action`; el script lo detecta, avisa y exporta solo los objetos visuales. Con
seguridad activada y una clave de cifrado permanente, la exportación incluye
también reglas y conectores.

Para importar en otro Kibana:

```sh
curl -X POST "https://127.0.0.1:5601/api/saved_objects/_import?overwrite=true" \
  -H 'kbn-xsrf: true' \
  -F "file=@config/elk/kibana/saved_objects/enginex-dashboards.ndjson"
```

## Evidencias

En `docs/plataforma/evidencias/48/`:

- `data-views.txt`: salida real de `crear_data_views.sh`.
- `dashboards.txt`: importación real de las 13 visualizaciones y los 3 dashboards.
- `exportacion.txt`: recuento de objetos exportados.
- `alertas-bloqueo.txt`: comprobación de que Kibana no tiene clave de cifrado
  permanente y por eso no se pueden crear reglas todavía.
