# Diseño Formal del Pipeline de Datos y Evidencias (SBD)

Este documento recoge el diseño del sistema de adquisición, transformación, orquestación, streaming y almacenamiento estructurado de **EngineX** utilizando **Polars**, **Prefect**, **Kafka** y **PostgreSQL**.

---

## 1. Inventario de fuentes, formatos y destinos

| Fuente | Formato de entrada | Frecuencia de actualización | ¿Tiempo real? | Transformaciones (Polars / Python) | Destino(s) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Manuales oficiales Mazda USA** (`rag/scrapers/scrapermazda.py`) | PDF + HTML/API JSON + imágenes PNG/JPEG | Bajo demanda (por rango de años) | No (batch bajo demanda) | Extracción de texto por página (`PyMuPDF`), normalización de saltos/guiones/puntos de índice, hash SHA-256 de imágenes, filtrado visual (`d1-2B`), fragmentación (800 chars, solape 100) | `data/docs/`, `data/images/`, `data/markdown/`, Kafka (`rag-chunks`), Logstash (`scrapermazda.log`) |
| **Catálogo web Mazda** (`data/csv/mazda-catalogo.csv`) | CSV estructurado | Tras cada ejecución del scraper o edición manual | **Sí** (vigilado en tiempo real por `rag/watch_docs.py`) | Limpieza de cabeceras y nulos (`NA`, `N/A`, `null`), deduplicación, normalización de años (`.5` → entero para filtros), traducción de combustible | PostgreSQL local web (`55432`) vía `actualizar_web`, Markdown + Kafka (`rag-chunks`) |
| **Manuales PDF en carpeta vigilada** (`data/docs/**/*.pdf`) | PDF | Continua al añadir archivos | **Sí** (`watchdog` en `rag/watch_docs.py` espera estabilidad de tamaño) | Conversión a Markdown estructurado con metadatos JSON por chunk y publicación de eventos en Kafka | `data/markdown/`, Kafka (`rag-chunks`), PostgreSQL (`5432`), Elasticsearch (`enginex-manuales`) |
| **Eventos de chunks** (topic Kafka `rag-chunks`) | JSON por fragmento/imagen | Continua (streaming) | **Sí** (consumo en lotes de hasta 500 mensajes / 2 s) | **Polars** (`rag/kafka_to_postgres.py`): colapsado de espacios (`\s+`), extracción de `anio` desde `title`, normalización de `marca` en minúsculas, separación en 3 tablas y deduplicación por `document_id` / `id` | PostgreSQL Docker (`5432`: tablas `documentos`, `fragmentos`, `imagenes`) |
| **Documentos / Logs de scraping** (`enginex.documents` y `data/logs/scraper/*.log`) | JSON (Kafka/HTTP) y texto plano | Continua / tras scraping | **Sí** (`file` + `sincedb` y Kafka/HTTP en Logstash) | Parseo `grok` en Logstash (`source_make`, `model_year`, `model_name`, `pdf_status`, `img_status`, `http_status`, `duration_ms`) | Elasticsearch (`enginex-documents`, `enginex-scraping-logs-YYYY.MM.dd`) |
| **Historial de consultas del chatbot** (`rag/api.py`) | JSON (`Respuesta`) | Por cada petición a `/preguntas`, `/chat/respuesta`, `/chat/agente` | **Sí** (inserción inmediata) | Validación Pydantic, enriquecimiento con `tiempo_respuesta_ms`, `fuentes` (`fragmento`, `puntuacion`) y `traza` | Elasticsearch (alias `enginex-historial` con política ILM y rollover) |

---

## 2. Procesamiento con Polars y validación de calidad

El procesamiento tabular con **Polars** interviene en dos puntos clave:
1. **Limpieza previa en ingesta CSV (`rag/loader.py`):** normaliza cabeceras, convierte valores centinela (`NA`, `N/A`, `null`, `None`) a nulos reales y elimina filas vacías o duplicadas antes de serializar cada fila para chunking.
2. **Limpieza en streaming (`rag/kafka_to_postgres.py` → `limpiar_datos`):**
   - Normaliza espacios múltiples en `content` (`str.replace_all(r"\s+", " ").str.strip_chars()`).
   - Extrae `anio` (`Int64`, `strict=False`) mediante regex sobre `title` (`^(\d{4})[-_]`).
   - Rellena `subcarpeta` nula con `"sin-marca"` y normaliza a minúsculas (`marca`).
   - Separa en tres conjuntos sin duplicados (`unique("document_id")` / `unique("id")`): `documentos`, `fragmentos` (texto) e `imagenes` (metadatos de imagen).

**Validación de calidad:**
- Restricciones de integridad en PostgreSQL (`NOT NULL`, `PRIMARY KEY`, `FOREIGN KEY ... ON DELETE CASCADE`).
- Deduplicación idempotente (`ON CONFLICT DO NOTHING`) en `guardar_en_postgres` para tolerar reentregas de Kafka sin duplicar filas.

---

## 3. Orquestación con Prefect y tolerancia a fallos

Todos los procesos principales están modelados como **flows** y **tasks** de Prefect (`rag/automatizaciones.py` levanta 5 deployments + `kafka_to_postgres` + `watch_docs`):
- `rag-chunking` (`rag/run_chunking.py`): task `process_file` configurada con **`retries=2`**, **`retry_delay_seconds=10`**, `cache_policy=NO_CACHE` y `ProcessPoolExecutor` para aislar la extracción PDF y publicar en Kafka. Al terminar con imágenes nuevas, dispara automáticamente `rag-limpieza-imagenes`.
- `rag-limpieza-imagenes` (`rag/limpieza_imagenes.py`): limitado en GPU (`limit=1`) para evitar desbordamientos de VRAM.
- `indexar-manuales` (`rag/indexar_manuales.py`): task `indexar_archivo` con `ThreadPoolTaskRunner` e idempotencia vía `_mget` (omite fragmentos ya indexados salvo `--force`).
- `scraper-mazda` (`rag/scrapers/scrapermazda.py`): task `scrapear_anio` con manejo de `requests.RequestException`, guardado atómico de CSV (`.csv.part` → `replace`) y escritura de log estructurado para Logstash.
- `actualizar-web` (`rag/actualizar_web.py`): sincroniza el catálogo CSV en la base web cuando `watch_docs.py` detecta un cambio de SHA-256.

**Tolerancia a fallos en Kafka + PostgreSQL:**
- Si PostgreSQL se reinicia o no está disponible temporalmente, los mensajes permanecen retenidos en el topic `rag-chunks` de Kafka (`auto.offset.reset=earliest`, `group.id=enginex-postgres`). Al recuperarse el consumidor, procesa los lotes pendientes sin pérdida de datos y sin duplicados gracias a `ON CONFLICT DO NOTHING`.

---

## 4. Diseño de PostgreSQL e índices (`rag/sql/`)

El esquema ([rag/sql/schema.sql](file:///home/g6/EngineX/rag/sql/schema.sql)) define tres tablas normalizadas:
- `documentos (document_id PK, titulo, fuente, marca, anio, creado_en)`
- `fragmentos (chunk_id PK, document_id FK → documentos ON DELETE CASCADE, pagina, fila, contenido, procesado_en)`
- `imagenes (chunk_id PK, document_id FK → documentos ON DELETE CASCADE, pagina, image_id, image_path)`

**Índices definidos para acelerar las consultas de [rag/sql/queries.sql](file:///home/g6/EngineX/rag/sql/queries.sql):**
- `idx_documentos_marca_anio ON documentos (marca, anio)`
- `idx_fragmentos_document_id ON fragmentos (document_id)`
- `idx_fragmentos_doc_pagina ON fragmentos (document_id, pagina)`
- `idx_imagenes_doc_pagina ON imagenes (document_id, pagina)`

**Verificación de eficiencia (`EXPLAIN ANALYZE`):**
Con el servicio `postgres` levantado (`docker compose up -d postgres`), se puede verificar el uso de los índices compuestos mediante:
```bash
docker compose exec -T postgres psql -U postgres -d postgres -c "EXPLAIN ANALYZE SELECT d.marca, d.anio, f.pagina, LEFT(f.contenido, 200) FROM fragmentos f JOIN documentos d ON d.document_id = f.document_id WHERE d.marca = 'mazda' AND d.anio = 2022 AND f.contenido ILIKE '%jack%' ORDER BY f.pagina LIMIT 10;"
```
El filtro `d.marca = 'mazda' AND d.anio = 2022` utiliza `idx_documentos_marca_anio` para acotar el conjunto de documentos antes de unir con `idx_fragmentos_document_id`, y la consulta por página exacta utiliza `idx_fragmentos_doc_pagina` e `idx_imagenes_doc_pagina`.
