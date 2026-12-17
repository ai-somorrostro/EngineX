# Mappings y plantillas de la plataforma

Todas las plantillas viven en `config/elk/elasticsearch/templates/` y se cargan con
`bash scripts/plataforma/cargar_plantillas.sh`. Los ajustes comunes (1 shard, 1 réplica)
viven en el component template `enginex-settings-comunes`; el analizador inglés con
sinónimos, en `enginex-analizadores-ingles`.

> `embedding` se mantiene en **768** dimensiones porque es lo que usa el embedder
> actual (`rag/indexar_manuales.py`). La documentación antigua hablaba de 384.

## Manuales · plantilla `enginex-manuales`

La plantilla aporta ambos analizadores. Cárgala antes de crear el índice.
El indexador comprueba que `text` use `enginex_ingles` y `enginex_ingles_busqueda`;
si se usó el analizador estándar, hay que reindexar.

`bash scripts/plataforma/reindexar_manuales.sh` crea o completa `enginex-manuales-v2`
y verifica el mapping y los conteos. En el servidor la API usa
`ELASTIC_INDEX=enginex-manuales-v2`. El índice original está disponible para
recuperación. En ese despliegue, para indexar manuales nuevos con el mismo
destino, usa `python -m rag.indexar_manuales --index enginex-manuales-v2` y la
clave del indexador si la conexión es HTTPS.

Para futuras migraciones, pausa las escrituras mientras se verifica la copia,
compara documentos y embeddings y cambia `ELASTIC_INDEX` solo después de comprobar
el recuento y una búsqueda en el destino.

| Campo | Tipo | Por qué |
| --- | --- | --- |
| `make` | keyword | Agrupaciones por marca |
| `model` | keyword | Agrupaciones por modelo |
| `manual` | keyword | Identifica el manual y cuenta únicos |
| `document_page` | keyword | Página del documento tal y como la genera el chunking |
| `images` | keyword | Rutas de imágenes asociadas |
| `year` | integer | Filtros y rangos por año |
| `page` | integer | Página del PDF |
| `text` | text (`enginex_ingles`) | Búsqueda con stemming y sinónimos |
| `embedding` | dense_vector 768, `index: false` | Similitud vectorial; no se usa para agregar |

## `enginex-historial-000001` · plantilla `020-historial`

Patrón `enginex-historial-0*` para no capturar `enginex-historial-chats`.

| Campo | Tipo | Por qué |
| --- | --- | --- |
| `fecha` | date | Eje temporal de los dashboards |
| `pregunta` | text + `keyword` | Búsqueda y "preguntas más frecuentes" |
| `respuesta` | text | Texto completo de la respuesta |
| `marca`, `modelo`, `estado` | keyword | Agrupaciones directas (sin `.keyword`) |
| `anio` | integer | Filtros por año |
| `agente` | boolean | Distingue consultas del bucle agéntico |
| `manual_url` | keyword | Enlace al manual |
| `tiempo_respuesta_ms` | integer | Percentiles del dashboard de uso |
| `fuentes` | nested | Manual, página, URL, fragmento, puntuación e imágenes |
| `traza` | object | Traza de herramientas del agente |

`dynamic: false`: cualquier campo nuevo se ignora en lugar de crear mappings
inesperados. Si el código cambia, hay que añadirlo aquí a mano.

## `enginex-historial-chats` · plantilla `030-historial-chats`

Prioridad 300 para ganar al patrón del historial de preguntas. `dynamic: false`.
Campos principales: `fecha`, `id`, `propietario`, `revision`, `titulo`,
`anterior`, `contexto_ultima`, `ultima`, `pendiente`, `eligiendo`, `coche.*` y
`mensajes.*` (rol, texto, manual_url, coches, fuentes).

## `enginex-catalogo` · plantilla `enginex-catalogo`

`dynamic: strict` y las columnas exactas de `data/csv/mazda-catalogo.csv`:
`make`, `model`, `yearFrom`, `yearTo`, `codigo_modelo`, `es_ev`, `bodyType`,
`categoria`, `enginePowerBhp`, `engineFuelType`, `gearboxType`, `drivetrain`,
`seats`, `engineDisplacement`, `ruta_pdf`, `ruta_imagenes`, más `@timestamp`.
`engineDisplacement` es `keyword` porque los valores son del estilo `2.5 L`.

## `enginex-scraping-logs-*` · plantilla `enginex-scraping-logs`

Índice diario, `dynamic: strict`. Campos: `@timestamp`, `nivel`, `scraper`,
`anio`, `modelo`, `pdf`, `img`, `http_status`, `duration_ms`, `filas`,
`errores`, `duracion_s`, `mensaje`, `fichero`, `tags`.
El pipeline de Logstash emite exactamente estos campos a partir del formato
real de `data/logs/scraper/scrapermazda.log`.

## `enginex-scraping-errores-*` · plantilla `enginex-scraping-errores`

Líneas que no cumplen el grok: `@timestamp`, `mensaje`, `linea`, `fichero`, `tags`.

## `enginex-documents` · plantilla `070-documents`

`dynamic: false` porque el input HTTP de Logstash añade campos ECS. Campos del
chunk: `id`, `document_id`, `title`, `source`, `subcarpeta`, `make`, `model`,
`manual`, `year`, `page`, `row`, `image_id`, `image_path`, `images`, `content`.
