# Diseño Formal del Pipeline de Datos y Evidencias (SBD)

Este documento recoge el diseño del sistema de adquisición, transformación, orquestación, streaming y almacenamiento estructurado de **EngineX** utilizando **Polars**, **Prefect**, **Kafka** y **PostgreSQL**.

---

## 0. Mapa rápido del código SBD

Para facilitar la localización de cada componente en el repositorio:

| Componente | Archivo(s) | Responsabilidad |
| :--- | :--- | :--- |
| **Adquisición (Scraping + Watchdog)** | [rag/scrapers/scrapermazda.py](../rag/scrapers/scrapermazda.py), [rag/watch_docs.py](../rag/watch_docs.py) | Descarga de manuales/catálogo Mazda y detección en tiempo real de nuevos PDFs/CSVs |
| **Limpieza y transformación Polars** | [rag/loader.py](../rag/loader.py) (`csv_sections`), [rag/kafka_to_postgres.py](../rag/kafka_to_postgres.py) (`limpiar_datos`) | Normalización de CSV, limpieza en streaming, validación de años/marcas e integridad |
| **Productor Kafka** | [rag/kafka_producer.py](../rag/kafka_producer.py) | Publicación con `acks="all"`, callback `on_delivery` y verificación en `flush()` |
| **Consumidor Kafka → PostgreSQL** | [rag/kafka_to_postgres.py](../rag/kafka_to_postgres.py) | Consumo por lotes, `enable.auto.commit=False`, tabla de rechazos y commit manual tras SQL |
| **Orquestación Prefect** | [rag/automatizaciones.py](../rag/automatizaciones.py), [rag/run_chunking.py](../rag/run_chunking.py), [rag/limpieza_imagenes.py](../rag/limpieza_imagenes.py), [rag/indexar_manuales.py](../rag/indexar_manuales.py), [rag/actualizar_web.py](../rag/actualizar_web.py) | Arranque de deployments, dependencias entre etapas y reintentos |
| **Esquema y consultas PostgreSQL** | [rag/sql/schema.sql](../rag/sql/schema.sql), [rag/sql/queries.sql](../rag/sql/queries.sql) | Tablas normalizadas (`documentos`, `fragmentos`, `imagenes`, `ingesta_rechazos`) e índices |
| **Pruebas automatizadas SBD** | [rag/tests/test_sbd_pipeline.py](../rag/tests/test_sbd_pipeline.py) | Pruebas unitarias de Polars, Kafka, PostgreSQL y políticas de reintento Prefect |

---

## 1. Inventario de fuentes, dependencias y modos de ejecución

| Fuente | Formato de entrada | Modo de ejecución | ¿Tiempo real? | Transformaciones (Polars / Python) | Destino(s) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Manuales oficiales Mazda USA** (`rag/scrapers/scrapermazda.py`) | PDF + HTML/API JSON + imágenes PNG/JPEG | **Bajo demanda** (manual o Prefect `scraper-mazda`) | No (batch bajo demanda) | Extracción de texto, normalización de saltos/guiones, hash SHA-256 de imágenes, escritura atómica de CSV | `data/docs/`, `data/images/`, `data/csv/mazda-catalogo.csv`, Logstash (`scrapermazda.log`) |
| **Catálogo web Mazda** (`data/csv/mazda-catalogo.csv`) | CSV estructurado | **Automático** al modificarse (SHA-256 en `watch_docs.py`) o **bajo demanda** | **Sí** (`watchdog`) | Limpieza de cabeceras y centinelas (`NA`, `N/A`, `null`, `None`), deduplicación, normalización de años (`.5` → entero) | PostgreSQL web (`55432`) vía `actualizar-web`, Markdown + Kafka (`rag-chunks`) |
| **Manuales PDF en carpeta vigilada** (`data/docs/**/*.pdf`) | PDF | **Automático** al añadir archivo (`watch_docs.py`) o **bajo demanda** (`run_chunking.py`) | **Sí** (`watchdog` espera fin de copia) | Extracción por página (`Docling`), limpieza de texto, fragmentación (800 chars, solape 100) y publicación en Kafka | `data/markdown/`, Kafka (`rag-chunks`), PostgreSQL (`5432`), Elasticsearch (`enginex-manuales`) |
| **Eventos de chunks** (topic Kafka `rag-chunks`) | JSON por fragmento/imagen | **Automático** (daemon `kafka_to_postgres.py` lanzado por `automatizaciones.py`) | **Sí** (lotes de hasta 500 mensajes / 2 s) | Validación estricta (`separar_eventos`) + **Polars** (`limpiar_datos`): espacios (`\s+`), `anio` (`1886..2100`), `marca`, deduplicación e integridad | PostgreSQL (`5432`: `documentos`, `fragmentos`, `imagenes`, `ingesta_rechazos`) |
| **Documentos / Logs de scraping** (`data/logs/scraper/*.log`) | Texto plano estructurado | **Automático** (Logstash `file` + `sincedb`) | **Sí** | Parseo `grok` en Logstash (`source_make`, `model_year`, `model_name`, `pdf_status`, `img_status`, `http_status`, `duration_ms`) | Elasticsearch (`enginex-scraping-logs-YYYY.MM.dd`) |
| **Historial de consultas del chatbot** (`rag/api.py`) | JSON (`Respuesta`) | **Automático** por petición HTTP (`/preguntas`, `/chat/*`) | **Sí** (inserción inmediata) | Validación Pydantic, enriquecimiento con `tiempo_respuesta_ms`, `fuentes` y `traza` | Elasticsearch (`enginex-historial` con ILM y rollover) |

### Dependencias entre procesos

```mermaid
flowchart LR
    S["scrapermazda (Bajo demanda)"] --> PDF["data/docs/*.pdf"]
    S --> CSV["data/csv/mazda-catalogo.csv"]
    PDF -->|"Automático: watch_docs"| CH["rag-chunking (Prefect)"]
    CSV -->|"Automático: watch_docs (SHA-256)"| AW["actualizar-web (Prefect)"]
    AW --> PGW["PostgreSQL Web (55432)"]
    CH -->|"Si hay imágenes nuevas"| LI["rag-limpieza-imagenes (Prefect, limit=1)"]
    CH -->|"Publica chunks (acks=all)"| K["Kafka topic: rag-chunks"]
    CH --> MD["data/markdown/*.md"]
    MD -->|"Bajo demanda: indexar-manuales"| ES["Elasticsearch (enginex-manuales)"]
    K -->|"Automático: kafka_to_postgres"| POL["Polars: limpiar_datos"]
    POL --> PGS["PostgreSQL SBD (5432)"]
```

La evidencia de ejecución completa integrada de este recorrido se encuentra en [docs/evidencias/sbd/prueba_kafka_a_postgres.txt](evidencias/sbd/prueba_kafka_a_postgres.txt) y [docs/evidencias/sbd/evidencias_prefect.md](evidencias/sbd/evidencias_prefect.md).

---

## 2. Procesamiento con Polars y validación de calidad

El procesamiento tabular con **Polars** interviene en dos etapas:

1. **Limpieza previa en ingesta CSV ([rag/loader.py](../rag/loader.py) → `csv_sections`):**
   - Lee con `infer_schema_length=0` para evitar inferencias erróneas de tipo en columnas mixtas.
   - Normaliza nombres de columna (`strip()`), colapsa espacios múltiples (`\s+`) y convierte a `None` tanto cadenas vacías como centinelas con o sin espacios (`""`, `"NA"`, `"N/A"`, `"null"`, `"None"`).
   - Elimina filas completamente nulas y filas duplicadas manteniendo el orden (`unique(maintain_order=True)`).
2. **Limpieza y validación en streaming ([rag/kafka_to_postgres.py](../rag/kafka_to_postgres.py) → `limpiar_datos`):**
   - Normaliza espacios en `content` (`str.replace_all(r"\s+", " ").str.strip_chars()`).
   - Extrae el prefijo de 4 dígitos de `title` (`^(\d{4})[-_]`), convierte con `cast(pl.Int64, strict=False)` y valida el rango automotriz (`is_between(1886, 2100)`). Los valores que no cumplen formato o rango quedan explícitamente como `NULL` en `anio` sin descartar el documento, registrando en el log tanto `sin_anio` como `anio_fuera_rango`.
   - Normaliza `subcarpeta` vacía o nula a `"sin-marca"` y convierte `marca` a minúsculas.

### Criterios de deduplicación e integridad referencial

- **`documentos`:** `unique("document_id", keep="first", maintain_order=True)` porque `document_id` es la ruta relativa canónica del manual/CSV y todos sus chunks comparten metadatos de documento.
- **`fragmentos`:** `unique("id", keep="first", maintain_order=True)` porque `id` (`{document_id}#p{page}-{part}` o `#r{row}-{part}`) identifica unívocamente cada fragmento y garantiza idempotencia ante reentregas de Kafka.
- **`imagenes`:** `unique("id", keep="first", maintain_order=True)` porque `id` incluye página y hash SHA-256 de la imagen.
- **Comprobación de integridad antes de PostgreSQL:** `limpiar_datos` ejecuta anti-joins (`frags.join(docs, on="document_id", how="anti")` e `imgs.join(docs, on="document_id", how="anti")`) para verificar que `huerfanos == 0` antes de invocar `guardar_en_postgres`.
- **Pruebas con datos incompletos y formatos inesperados:** Validadas en [rag/tests/test_sbd_pipeline.py](../rag/tests/test_sbd_pipeline.py) (`6/6` tests OK) y en la ejecución real registrada en [docs/evidencias/sbd/ejemplo_polars_limpieza.txt](evidencias/sbd/ejemplo_polars_limpieza.txt) y [docs/evidencias/sbd/prueba_kafka_a_postgres.txt](evidencias/sbd/prueba_kafka_a_postgres.txt).

---

## 3. Orquestación con Prefect y tolerancia a fallos

Todos los procesos principales están modelados como **flows** y **tasks** de Prefect ([rag/automatizaciones.py](../rag/automatizaciones.py) levanta 5 deployments con `--serve` más `kafka_to_postgres` y `watch_docs`), con mecanismos de reintento en todas las tareas:

- `scrapear-anio` (`rag/scrapers/scrapermazda.py`): `retries=2, retry_delay_seconds=10`, guardado atómico de CSV (`.csv.part` → `replace`) y log estructurado para Logstash.
- `process_file` (`rag/run_chunking.py`): `retries=2, retry_delay_seconds=10`, `ProcessPoolExecutor` para aislar la extracción PDF; al finalizar con imágenes nuevas dispara `run_deployment("rag-limpieza-imagenes/limpieza-imagenes")`.
- `limpiar_lotes_globales` (`rag/limpieza_imagenes.py`): `retries=1, retry_delay_seconds=5`, `limit=1` en el deployment para proteger VRAM.
- `indexar-manual` (`rag/indexar_manuales.py`): `retries=2, retry_delay_seconds=5`, idempotencia vía `_mget` en Elasticsearch.
- `importar-catalogo-web` (`rag/actualizar_web.py`): `retries=2, retry_delay_seconds=5`, sincroniza la tabla `catalogo` cuando `watch_docs.py` detecta un cambio de SHA-256.
- `limpiar_datos` (`retries=1, retry_delay_seconds=2`) y `guardar_en_postgres` (`retries=2, retry_delay_seconds=3` con `retry_condition_fn=fallo_transitorio`) en `rag/kafka_to_postgres.py`.

Las evidencias de ejecuciones reales en Prefect UI/API y la prueba de fallo controlado con recuperación automática (`run_count: 2` → `COMPLETED`) se detallan en [docs/evidencias/sbd/evidencias_prefect.md](evidencias/sbd/evidencias_prefect.md).

---

## 4. Implementación de Kafka (Productor y Consumidor)

- **Productor ([rag/kafka_producer.py](../rag/kafka_producer.py)):**
  - Configura `acks="all"` en `crear_producer()`.
  - Registra el callback `on_delivery=confirmar` para cada mensaje y ejecuta `producer.poll(0)` durante el encolado.
  - Ejecuta `producer.flush(timeout=10)` y lanza `RuntimeError` si quedan mensajes sin confirmar o si algún callback reportó error.
- **Consumidor ([rag/kafka_to_postgres.py](../rag/kafka_to_postgres.py)):**
  - Desactiva explícitamente la confirmación automática (`"enable.auto.commit": False`, `"enable.auto.offset.store": False`, `"auto.offset.reset": "earliest"`).
  - `separar_eventos(lote)` valida JSON, codificación UTF-8, tipos e identificadores obligatorios; los mensajes corruptos o incompletos se desvían a `ingesta_rechazos` (guardando topic, partición, offset, motivo y huella SHA-256) sin bloquear el lote válido.
  - `confirmar_lote(consumer, lote)` ejecuta `consumer.commit(offsets=..., asynchronous=False)` **únicamente después** de que `guardar_en_postgres` complete la transacción SQL. Si PostgreSQL falla tras los reintentos, el offset no se confirma y el lote se reprocesa al recuperarse.

---

## 5. Diseño de PostgreSQL e índices (`rag/sql/`)

El esquema ([rag/sql/schema.sql](../rag/sql/schema.sql)) define cuatro tablas:
- `documentos (document_id PK, titulo, fuente, marca, anio, creado_en)`
- `fragmentos (chunk_id PK, document_id FK → documentos ON DELETE CASCADE, pagina, fila, contenido, procesado_en)`
- `imagenes (chunk_id PK, document_id FK → documentos ON DELETE CASCADE, pagina, image_id, image_path)`
- `ingesta_rechazos (topic, particion, kafka_offset, motivo, huella, registrado_en, PK (topic, particion, kafka_offset))`

**Índices definidos para acelerar [rag/sql/queries.sql](../rag/sql/queries.sql):**
- `idx_documentos_marca_anio ON documentos (marca, anio)`
- `idx_fragmentos_document_id ON fragmentos (document_id)`
- `idx_fragmentos_doc_pagina ON fragmentos (document_id, pagina)`
- `idx_imagenes_doc_pagina ON imagenes (document_id, pagina)`

La ejecución real sobre `enginex-postgres-1` (`5` manuales, `2931` fragmentos, `630` imágenes), las inserciones idempotentes (`ON CONFLICT DO NOTHING`), el registro de rechazos en `ingesta_rechazos` y el `EXPLAIN ANALYZE` (`0.281 ms` usando `idx_fragmentos_doc_pagina` e `idx_imagenes_doc_pagina`) están documentados en [docs/evidencias/sbd/prueba_kafka_a_postgres.txt](evidencias/sbd/prueba_kafka_a_postgres.txt).

---

## 6. Reproducibilidad y verificación

```bash
# 1. Levantar servicios base (PostgreSQL, Kafka, Prefect)
docker compose up -d postgres kafka prefect

# 2. Aplicar esquema SQL (si es primera ejecución)
docker compose exec -T postgres psql -U postgres -d postgres < rag/sql/schema.sql

# 3. Ejecutar pruebas unitarias SBD (Polars, Kafka, PostgreSQL, Prefect)
.venv/bin/python -m unittest discover -s rag/tests -v

# 4. Arrancar orquestación completa (deployments Prefect + kafka_to_postgres + watch_docs)
.venv/bin/python -m rag.automatizaciones
```
