# EngineX

**EngineX** es una plataforma web para explorar un catálogo de vehículos y consultar manuales de propietario. Su asistente, **Antonio Lobato**, responde en castellano con referencias a la página del manual y sus imágenes. El proyecto también incluye el pipeline de ingesta de datos y la infraestructura de búsqueda y observabilidad.

El proyecto reúne:

- Un catálogo de vehículos Mazda con fichas, manuales PDF e imágenes.
- Un asistente RAG local con búsqueda estándar y agéntica, citas a páginas y memoria de conversación.
- Una API FastAPI y una interfaz web Flask; la videollamada con ASR y TTS es opcional.
- Un pipeline de extracción y procesamiento con Prefect, Polars, Kafka y PostgreSQL.
- Un clúster Elasticsearch de tres nodos con Logstash, Metricbeat y dashboards de Kibana.

> El Compose predeterminado es el entorno local sin TLS. Para el despliegue TLS y el clúster de VMs, sigue la [guía de despliegue de la plataforma](docs/plataforma/despliegue.md). Ese entorno usa `docker-compose.plataforma.yml`, variables de `.env.example` y volúmenes separados; no arranques los dos entornos a la vez porque comparten puertos.

Repositorio: [ai-somorrostro/EngineX](https://github.com/ai-somorrostro/EngineX)

## Contenido

- [Arquitectura](#arquitectura)
- [Estructura del repositorio](#estructura-del-repositorio)
- [Inicio rápido](#inicio-rápido)
- [Pipeline de datos, búsqueda y asistente](#datos-búsqueda-y-chatbot)
- [Documentación detallada](#documentación-detallada)
- [Autores](#autores)

## Arquitectura

```mermaid
flowchart TD
    A["PDF y CSV"] --> B["Extracción, limpieza y fragmentación"]
    B --> C["Markdown e imágenes filtradas (d1-2B)"]
    C --> D["EmbeddingGemma-300m (768 dims) e indexador"]
    D --> E["Índice enginex-manuales en Elasticsearch"]
    B --> F["Kafka (rag-chunks) → Polars → PostgreSQL (5432)"]
    A2["Logs del scraper y CSV catálogo"] --> L1["Logstash (grok + sincedb)"]
    L1 --> E2["Elasticsearch (logs diarios, catálogo, historial)"]
    G["Pregunta en la web (Flask)"] --> H{"¿Catálogo o manual?"}
    H -->|Catálogo| I["API: consulta CSV y manuales disponibles"]
    H -->|Manual| J["POST /chat/interpretar: extrae marca, modelo y año"]
    J --> K["API: Qwen4 traduce y prepara la consulta en inglés"]
    K --> L["Búsqueda estándar o agéntica (4 herramientas) en Elasticsearch"]
    E --> L
    L --> M["Qwen4-35B-A3B redacta en castellano con citas JSON estrictas"]
    M --> N["Web: respuesta, página PDF, imágenes y traza"]
    M --> E2
    I --> N
```

## Estructura del repositorio

| Carpeta / Archivo | Qué contiene |
| --- | --- |
| [`Web/`](Web/README.md) | Catálogo Flask, interfaz del asistente, videollamada, proxy a la API y [`Web/Dockerfile`](Web/Dockerfile). |
| [`rag/`](rag/api.py) | API FastAPI, scraper, Prefect, fragmentación, Kafka, limpieza visual, ASR, TTS, videollamada y [`rag/Dockerfile`](rag/Dockerfile). |
| [`rag/asistente/`](rag/asistente/__init__.py) y [`rag/infra/`](rag/infra/config.py) | Lógica modular del asistente: agente de búsqueda, recuperación híbrida, prompts LLM, servidor `llama-server` y configuración. |
| [`modelos/`](modelos/README.md) | Pesos locales (`chat/`, `embeding/`, `decision/`, `audio-texto/`, `tts/`) y binarios (`programas/llama.cpp`, `fish-speech`). |
| `modelos_embeding/`, `modelos_chat/`, `modelos_decision/` | Código del embedder (`embeddinggemma-300m`) y bancos de pruebas automatizados de embeddings, chat e imágenes. |
| `data/` | Manuales PDF (`data/docs/<marca>/`), CSV (`data/csv/`), Markdown (`data/markdown/`), imágenes (`data/images/`) y logs (`data/logs/`). |
| `config/` y [`docker-compose.yml`](docker-compose.yml) | Configuración local y plataforma de Elasticsearch, Kibana, Logstash y Metricbeat, más definición de servicios Docker. |
| `scripts/plataforma/` | Scripts para certificados, plantillas, ILM, API keys, consultas, data views, dashboards, alertas y pruebas HA. |
| [`rag/sql/`](rag/sql/schema.sql) | Esquema relacional (`documentos`, `fragmentos`, `imagenes`), índices y consultas de verificación en PostgreSQL. |
| `docs/` y `Reto/` | Diseños, evaluaciones, comparativas, evidencias SBD/BDA/MIA y material del reto. |

---

## Inicio rápido

### Requisitos previos

- **Docker y Docker Compose v2**. En Linux, Elasticsearch requiere `vm.max_map_count >= 262144`; si hace falta, configura el anfitrión con `sudo sysctl -w vm.max_map_count=262144`.
- **Python 3.10 o superior** para ejecutar código en el anfitrión. Las dependencias se mantienen por componente: [`Web/requirements.txt`](Web/requirements.txt) para Flask y [`rag/Dockerfile`](rag/Dockerfile) para la API. El Compose instala las dependencias de sus contenedores.
- **Modelos preparados en `modelos/`** (no incluidos en Git por tamaño):
  - Chat GGUF en `modelos/chat/`: `Qwen4-35B-A3B-UD-Q4_K_XL.gguf` y su proyector multimodal `Qwen4-35B-A3B-UD-Q4_K_XL-mmproj.gguf` (usado por `llama-server` en `modelos/programas/llama.cpp/llama-b13141`).
  - Embeddings en `modelos/embeding/`: caché local de `google/embeddinggemma-300m` (`HF_HUB_CACHE=modelos/embeding`).
  - Limpieza visual en `modelos/decision/d1-2B/`.
  - Videollamada (opcional): `Qwen3-ASR-1.7B` en `modelos/audio-texto/Qwen3-ASR-1.7B/` y `s2-pro` en `modelos/tts/s2-pro/` con `fish-speech`.
- **PostgreSQL cliente/servidor en el anfitrión** (`pg_config` o `ENGINEX_POSTGRES_BIN`) solo si arrancas la web fuera de Docker con `Web/postgres_local.sh`.

Los pesos y las cachés de modelos no se distribuyen en Git. Las rutas predeterminadas de chat están en [`rag/infra/config.py`](rag/infra/config.py); `HF_HUB_CACHE` indica dónde guardar la caché de embeddings. Consulta [modelos/README.md](modelos/README.md) para el inventario de modelos. Las funciones de chat y voz necesitan que los modelos requeridos estén instalados y que sus servicios estén disponibles.

### 1. Arrancar la infraestructura con Docker Compose

Desde la raíz del proyecto, existen dos formas de levantar los servicios definidos en [`docker-compose.yml`](docker-compose.yml):

**Opción A · Stack completo en contenedores (recomendada para una primera ejecución):**
Levanta Elasticsearch, Kibana, Logstash, Metricbeat, PostgreSQL, Kafka, Prefect, FastAPI y la web Flask. El comando omite `ngrok`, que requiere un token:

```sh
docker compose up -d postgres postgres-web kafka prefect first-node second-node third-node kibana logstash metricbeat api web
docker compose ps
curl -fsS "http://127.0.0.1:9200/_cluster/health?wait_for_status=yellow&timeout=60s"
```

En el Compose local, la web escucha en el contenedor por `8085` y se publica en el anfitrión como `http://127.0.0.1:8086`. La primera vez, carga el catálogo de vehículos en PostgreSQL:

```sh
docker compose exec web python importar_datos.py
```

Luego abre [`http://127.0.0.1:8086/`](http://127.0.0.1:8086/) o [`http://127.0.0.1:8086/asistente`](http://127.0.0.1:8086/asistente). Si el puerto `8086` está ocupado, cambia el puerto del anfitrión en `docker-compose.yml` y usa el nuevo en el navegador.

> La API en Docker se conecta a los servidores de inferencia del anfitrión mediante `host.docker.internal` (`LLAMA_SERVER_URL`, por defecto `http://host.docker.internal:11435`; TTS, por defecto `http://host.docker.internal:8010/v1/tts`). Puedes iniciar esos servidores con GPU en el anfitrión o usar la Opción B, donde la API gestiona `llama-server` bajo demanda.

**Opción B · Servicios de datos en Docker + API y Web en el anfitrión (desarrollo con GPU local):**

1. Arranca la capa de datos y observabilidad:
   ```sh
   docker compose up -d postgres kafka prefect first-node second-node third-node kibana logstash metricbeat
   ```
2. Crea y activa `.venv`, instala las dependencias de la API y de la web, y arranca FastAPI. En este modo la API puede gestionar `llama-server` en `127.0.0.1:11435` y liberar la GPU tras 120 s de inactividad:
   ```sh
   python3 -m venv .venv
   source .venv/bin/activate
   python -m pip install fastapi 'uvicorn[standard]' pydantic pillow polars sentence-transformers torch
   python -m pip install -r Web/requirements.txt
   export HF_HUB_CACHE="$PWD/modelos/embeding"
   python -m uvicorn rag.api:app --host 127.0.0.1 --port 8000
   ```
3. En otra terminal, arranca el PostgreSQL local de la web (`127.0.0.1:55432`), importa el catálogo y lanza Flask:
   ```sh
   cd Web
   source ../.venv/bin/activate
   bash postgres_local.sh
   python importar_datos.py
   python -m flask --app app run --host 127.0.0.1 --port 8085
   ```

> **Puertos, ngrok y datos:** `docker compose up -d` sin listar servicios incluye también `ngrok` (requiere `NGROK_AUTHTOKEN` en `.env` y reenvía al puerto web del anfitrión, `8086` en la configuración local actual). Elasticsearch 9.5.5 usa volúmenes `elasticsearch9_*`; no reutilices volúmenes de Elasticsearch 8.17. `docker compose stop` y `docker compose down` conservan los volúmenes; `docker compose down -v` los borra. Para parar el PostgreSQL local de `Web/`, ejecuta `bash Web/postgres_local.sh stop`. El antiguo `stack/` nativo está retirado y también usaba el puerto `5601`.

| Servicio | Dirección local |
| --- | --- |
| Web Flask (Catálogo, Asistente y Videollamada) | Docker Compose: `http://127.0.0.1:8086` · anfitrión: `http://127.0.0.1:8085` (`/asistente`, `/videollamada`) |
| API FastAPI (Documentación Swagger) | `http://127.0.0.1:8000/docs` |
| Elasticsearch (`first-node` / `second-node` / `third-node`) | `http://127.0.0.1:9200` / `9201` / `9202` |
| Kibana | `http://127.0.0.1:5601` |
| Logstash (HTTP input / API monitorización) | `http://127.0.0.1:8080` / `http://127.0.0.1:9600` |
| Prefect | `http://127.0.0.1:4200` |
| Kafka (cliente del host) | `localhost:9092` |
| PostgreSQL ingesta (Docker) / PostgreSQL Web | `127.0.0.1:5432` / `127.0.0.1:55432` |

### Cargar los manuales en Elasticsearch

Con Elasticsearch activo y `.venv` activado:

```sh
python -m rag.indexar_manuales
```

Si partes de PDFs y CSVs nuevos en `data/docs/<marca>/` y `data/csv/`:

```sh
python -m rag.run_chunking --no-kafka
python -m rag.indexar_manuales
```

- `--no-kafka` genera Markdown e imágenes sin publicar en Kafka; omítelo si quieres publicar los fragmentos en `rag-chunks`.
- Usa `--force` en `rag.indexar_manuales` si recreas el índice desde cero (por ejemplo, al cambiar de modelo de embeddings y dimensión de vectores: 768 dims con `embeddinggemma-300m` frente a 384 de MiniLM).
- Comprueba los fragmentos indexados: `curl -fsS http://127.0.0.1:9201/enginex-manuales/_count`.

### Comprobación rápida del sistema

En el modo Docker, abre [http://127.0.0.1:8086/asistente](http://127.0.0.1:8086/asistente); en el modo con la web en el anfitrión, usa el puerto `8085`:

1. Escribe `«Lístame los modelos de Audi»` → debe listar los modelos disponibles sin pedir vehículo.
2. En un chat nuevo escribe `«¿Qué supervisa el TPMS?»` y responde `«Mazda CX-30 de 2026»` cuando pida el coche → debe citar la página **219** del PDF.
3. Pregunta cómo cambiar los frenos en ese mismo coche → debe avisar de que las páginas recuperadas no explican el procedimiento (`sin_evidencia`).

La videollamada se abre en `/videollamada` (requiere localhost o HTTPS para permisos de cámara y micrófono).

<details>
<summary>Resolución de problemas habituales</summary>

- **Elasticsearch no arranca (`max virtual memory areas vm.max_map_count [65530] is too low`):** ejecuta `sudo sysctl -w vm.max_map_count=262144` en el anfitrión.
- **Error de dimensiones en `rag.indexar_manuales`:** si el índice previo se creó con otro modelo de embeddings (p. ej. 384 dims) y ahora usas `embeddinggemma-300m` (768 dims), ejecuta `python -m rag.indexar_manuales --force`.
- **Error `503 No se pudo consultar el modelo local` o `llama-server` no encontrado:** comprueba que existen `modelos/chat/Qwen4-35B-A3B-UD-Q4_K_XL.gguf` y `modelos/programas/llama.cpp/llama-b13141/llama-server`. Si corres `api` dentro de Docker, lanza `llama-server` en el anfitrión o usa la Opción B.
- **Conflicto de puertos entre Compose local y plataforma TLS:** detén primero el proyecto local (`docker compose down`) antes de exportar `COMPOSE_FILE=docker-compose.plataforma.yml`.
- **`address already in use`:** comprueba qué proceso usa el puerto publicado. En el Compose local, el primer puerto de `127.0.0.1:8086:8085` es el del anfitrión; cámbialo por uno libre. Si usas `ngrok`, cambia también su puerto de destino.
- **Error de conexión a PostgreSQL web:** si usas `Web/postgres_local.sh` en local, asegúrate de que el contenedor `postgres-web` no esté ocupando el puerto `55432` al mismo tiempo.

</details>

---

## Datos, búsqueda y chatbot

### 1. Ingesta, limpieza y almacenamiento (Oier · PIA y SBD)

Documenta la recogida de datos, limpieza con **Polars**, orquestación con **Prefect**, streaming con **Kafka** y almacenamiento relacional en **PostgreSQL**.

- **Diseño técnico y diagramas:** [Diseño del pipeline SBD](docs/diseno-pipeline-sbd.md) · [Diagrama del recorrido de los datos](docs/evidencias/sbd/diagrama_recorrido_datos.png) · [Diagrama ER PostgreSQL](docs/evidencias/sbd/diagrama_er_postgresql.png) · [Guía interna del funcionamiento](documentacion.md)

#### PIA · Recogida de datos

El módulo [`rag/scrapers/scrapermazda.py`](rag/scrapers/scrapermazda.py) obtiene datos de fuentes públicas de Mazda USA respetando pausas entre modelos (`--pausa`) y evitando redescargar ficheros ya existentes:

- **Fuentes usadas:** API de catálogo por año (`mazdausa.com/api/vehicles/<anio>/all`), página de manuales (`owners/how-to-use-my-mazda`), especificaciones JSON-LD `seoSchemaFromAem` (`vehicles/<modelo>`), fotografía principal (`news.mazdausa.com`), además de PDFs y CSVs locales en `data/docs/<marca>/` y `data/csv/`.
- **Cómo se inicia la recogida automática:**
  - Ejecución bajo demanda del scraper: `python -m rag.scrapers.scrapermazda --anios 2024 2025 2026`
  - Vigilancia automática en tiempo real: [`python -m rag.automatizaciones`](rag/automatizaciones.py) inicia [`rag/watch_docs.py`](rag/watch_docs.py), que monitoriza con `watchdog` la llegada de PDFs en `data/docs/` (esperando estabilidad de tamaño) y cambios de hash SHA-256 en `data/csv/mazda-catalogo.csv`.
- **Archivos que genera:** manuales en `data/docs/mazda/*.pdf`, fotos principales en `data/images/mazda/<modelo>/*.png`, catálogo consolidado en [`data/csv/mazda-catalogo.csv`](data/csv/mazda-catalogo.csv) (escritura atómica `.csv.part`), registros en `data/logs/scraper/scrapermazda.log` y Markdown fragmentados en `data/markdown/`.
- **Cómo saber si una fuente ha fallado:**
  - En `data/logs/scraper/scrapermazda.log` (ingerido por Logstash hacia `enginex-scraping-logs-*`), cada fallo queda registrado con `ERROR`, `pdf=ERR` o `img=ERR` y el código HTTP (`status=404`, `500`, etc.); si falla `/api/vehicles/<anio>/all`, Prefect registra `WARNING Año <anio> omitido`.
  - En `/tmp/watch_docs.log` aparecen trazas `[ERROR] No se pudo leer ...` o `[ERROR] No se pudo lanzar ...`.
  - En el panel de Prefect (`http://127.0.0.1:4200`), `process_file` reintenta (`retries=2`) y marca en rojo las tareas fallidas.
- **Ejemplo verificado de entrada y salida:** [ejemplo_entrada_salida_ingesta.md](docs/evidencias/sbd/ejemplo_entrada_salida_ingesta.md) (JSON `/api/vehicles/2026/all` + PDF `2026-cx-30-owners-manual.pdf` → fila limpia en CSV, traza `INFO [mazda] 2026 mazda-cx-30: pdf=OK img=OK status=200 duration_ms=...` y chunks Markdown con metadatos JSON).

#### SBD · Preparación de datos con Polars

Con `.venv` activado (incluye `polars`, `prefect`, `confluent-kafka`, `psycopg`, `docling`, `watchdog`, `requests`, `beautifulsoup4`, `lxml` y `pillow`) y los servicios base levantados (`docker compose up -d postgres kafka prefect`):

1. **Preprocesado CSV ([`rag/loader.py`](rag/loader.py) → `csv_sections`):** normaliza cabeceras, convierte valores centinela (`""`, `NA`, `N/A`, `null`, `None`) a nulos reales, colapsa espacios repetidos y elimina filas vacías o duplicadas (`395` filas brutas → `394` útiles en `mazda-catalogo.csv`).
2. **Limpieza en streaming ([`rag/kafka_to_postgres.py`](rag/kafka_to_postgres.py) → `limpiar_datos`):** sobre cada lote JSON recibido de Kafka, Polars compacta `\s+` en `content`, extrae el entero `anio` mediante regex `^(\d{4})[-_]` sobre `title`, normaliza `marca` en minúsculas (`sin-marca` si falta) y divide el DataFrame en tres conjuntos sin duplicados (`documentos`, `fragmentos` e `imagenes`).
- **Ejemplo real y muestra final:** [ejemplo_polars_limpieza.txt](docs/evidencias/sbd/ejemplo_polars_limpieza.txt) y [muestra_datos_finales.json](docs/evidencias/sbd/muestra_datos_finales.json).

#### SBD · Ejecución (Prefect, Kafka y PostgreSQL)

1. **Orquestación con Prefect:**
   ```sh
   python -m rag.automatizaciones        # Arranca 5 deployments Prefect + watch_docs + kafka_to_postgres
   python -m rag.automatizaciones --stop # Detiene los 7 procesos locales (sin parar Docker)
   ```
   Troceado manual sobre un PDF:
   ```sh
   python -m rag.run_chunking --file data/docs/mazda/2026-cx-30-owners-manual.pdf --force
   ```
   Si extrae imágenes nuevas, dispara automáticamente en Prefect el deployment `rag-limpieza-imagenes/limpieza-imagenes` ([`rag/limpieza_imagenes.py`](rag/limpieza_imagenes.py)).
2. **Kafka (`rag-chunks`):**
   - **Consumidor ([`rag/kafka_to_postgres.py`](rag/kafka_to_postgres.py)):** escucha `rag-chunks` en `localhost:9092` (`group.id=enginex-postgres`, lotes de hasta 500 mensajes cada 2 s) e inserta en PostgreSQL con `ON CONFLICT DO NOTHING`.
   - **Productor ([`rag/kafka_producer.py`](rag/kafka_producer.py)):** `run_chunking.py` publica automáticamente al omitir `--no-kafka`. Prueba puntual:
     ```sh
     python -c "from rag.kafka_producer import crear_producer, publicar_chunks; p = crear_producer(); print(publicar_chunks(p, [{'id':'demo#p1-1','document_id':'docs/mazda/demo.pdf','title':'2026-demo','source':'manual_pdf','page':1,'content':'Texto   de prueba'}], subcarpeta='mazda'))"
     ```
3. **PostgreSQL (`rag/sql/`):**
   ```sh
   docker compose exec postgres psql -U postgres -d postgres -f rag/sql/queries.sql
   ```
   Esquema y pruebas: [`schema.sql`](rag/sql/schema.sql) · [`queries.sql`](rag/sql/queries.sql) · [prueba_kafka_a_postgres.txt](docs/evidencias/sbd/prueba_kafka_a_postgres.txt) (incluye prueba de idempotencia y `EXPLAIN ANALYZE`).

| Pieza (Oier) | Enlaces | Qué contiene |
| --- | --- | --- |
| Recogida y vigilancia | [`scrapermazda.py`](rag/scrapers/scrapermazda.py) · [`watch_docs.py`](rag/watch_docs.py) | Scraper Mazda USA en Prefect y observador en tiempo real de PDFs/CSV. |
| Limpieza y chunking | [`loader.py`](rag/loader.py) · [`chunking.py`](rag/chunking.py) · [`limpieza_imagenes.py`](rag/limpieza_imagenes.py) | Limpieza PDF/Polars CSV, cortes 800/100 y filtrado visual `d1-2B`. |
| Flujos Prefect | [`run_chunking.py`](rag/run_chunking.py) · [`automatizaciones.py`](rag/automatizaciones.py) · [`actualizar_web.py`](rag/actualizar_web.py) | Orquestación de chunking, limpieza GPU, scraper y sincronización web. |
| Kafka | [`kafka_producer.py`](rag/kafka_producer.py) · [`kafka_to_postgres.py`](rag/kafka_to_postgres.py) | Publicación en `rag-chunks`, limpieza Polars en lotes e inserción SQL. |
| SQL y evidencias | [`schema.sql`](rag/sql/schema.sql) · [`queries.sql`](rag/sql/queries.sql) · [evidencias SBD](docs/evidencias/sbd/ejemplo_entrada_salida_ingesta.md) | Tablas normalizadas, 4 índices, consultas y trazas verificadas. |

---

### 2. Búsqueda, plataforma Elastic y estado del sistema (Erlaitz · BDA)

Documenta la carga con **Logstash**, el clúster **Elasticsearch** de 3 nodos, plantillas, **ILM**, **API keys**, **consultas**, **Metricbeat**, **Kibana**, **alertas** y la **prueba de alta disponibilidad**. Guía completa en [docs/plataforma/](docs/plataforma/README.md).

#### Carga de datos con Logstash (`config/elk/logstash/`)

- **Cómo funciona:** En el stack local ([`pipelines-local.yml`](config/elk/logstash/pipelines-local.yml)) y en el de plataforma ([`pipelines.yml`](config/elk/logstash/pipelines.yml)), Logstash separa cada entrada en su propio pipeline para no cruzar configuraciones:
  - `enginex-documentos`: escucha el topic Kafka `enginex.documents` y peticiones HTTP en `:8080`, y escribe en `enginex-documents`.
  - `enginex-scraping-logs`: lee `data/logs/scraper/*.log` con `start_position => "beginning"` y usa `sincedb_path => "/usr/share/logstash/data/sincedb_scraping_logs"` para no reprocesar líneas ya leídas entre reinicios. Las líneas válidas se envían al índice diario `enginex-scraping-logs-%{+YYYY.MM.dd}` y las malformadas (`_grokparsefailure_scraper`) a `enginex-scraping-errores-*`.
  - `enginex-carga-inicial` (en plataforma): lee `data/csv/mazda-catalogo.csv` con `mode => "read"` y `fingerprint` para actualizar `enginex-catalogo` sin duplicar filas.
- **Ejemplo real de `grok` ([`020-filter-grok.conf`](config/elk/logstash/pipeline/scraping-logs/020-filter-grok.conf)):**
  - *Línea de entrada en `scrapermazda.log`:*
    `2026-12-11T10:02:33,123Z INFO [mazda] 2025 mazda-cx-5: pdf=ok img=ok status=200 duration_ms=1532`
  - *Campos extraídos:* `log_level="INFO"`, `source_make="mazda"`, `model_year="2025"`, `model_name="mazda-cx-5"`, `pdf_status="ok"`, `img_status="ok"`, `http_status=200` (int), `duration_ms=1532` (int) y `@timestamp` normalizado.
- Documentación y pruebas: [logstash.md](docs/plataforma/logstash.md) · [log de prueba](config/elk/logstash/pruebas/scraper.log)

#### Clúster Elasticsearch, índices, ILM y permisos

- **Tres nodos y reparto de datos:** `first-node` (`:9200`), `second-node` (`:9201`) y `third-node` (`:9202`), todos con roles `master,data,ingest` y quórum mínimo de 2 nodos. Las plantillas aplican `enginex-settings-comunes` (1 shard primario y 1 réplica) y `enginex-analizadores-ingles` para el texto de los manuales (`enginex-manuales`, con vector `dense_vector` de 768 dims).
- **Políticas de ciclo de vida (ILM):**
  - `enginex-historial-policy` ([`enginex-historial-policy.json`](config/elk/elasticsearch/ilm/enginex-historial-policy.json)): gestiona el alias `enginex-historial` (`enginex-historial-000001` inicial) con `rollover` a los 7 días o 1 GB en fase `hot`, paso a `warm` a los 7 días y borrado (`delete`) a los 90 días.
  - `enginex-scraping-logs-policy` ([`enginex-scraping-logs-policy.json`](config/elk/elasticsearch/ilm/enginex-scraping-logs-policy.json)): retención de 30 días para índices diarios `enginex-scraping-logs-YYYY.MM.dd` (`warm` + `shrink` a 1 shard a los 7 días, `delete` a los 30 días).
- **Seguridad y permisos (API keys):** En la plataforma TLS ([`docker-compose.plataforma.yml`](docker-compose.plataforma.yml)), [`crear_api_keys.sh`](scripts/plataforma/crear_api_keys.sh) crea 5 roles de mínimo privilegio (`enginex-logstash`, `enginex-asistente`, `enginex-indexador`, `enginex-desarrolladores`, `enginex-metricbeat`) y guarda las claves en `.env.api-keys` (ignorado por Git). En el stack local de desarrollo la seguridad permanece desactivada (`xpack.security.enabled: "false"`).
- Documentación y ficheros: [mappings.md](docs/plataforma/mappings.md) · [ilm.md](docs/plataforma/ilm.md) · [seguridad.md](docs/plataforma/seguridad.md) · [api-keys.md](docs/plataforma/api-keys.md) · [api-keys.json (sin secretos)](docs/plataforma/api-keys.json) · [plantillas](config/elk/elasticsearch/templates/indices/enginex-manuales.json)

#### Consultas a Elasticsearch (`docs/plataforma/consultas/`)

Las 8 consultas están definidas en JSON y se ejecutan con [`python scripts/plataforma/consultas.py`](scripts/plataforma/consultas.py) (o desde Kibana Dev Tools):

| Consulta | Qué responde | Técnicas aplicadas y resultado real verificado |
| --- | --- | --- |
| [`01-vehiculos-combustible-potencia.json`](docs/plataforma/consultas/01-vehiculos-combustible-potencia.json) | Coches de gasolina entre 150 y 250 CV excluyendo eléctricos | `bool` (`filter` + `must_not`) sobre `enginex-catalogo` → 41 vehículos de 311. |
| [`02-manuales-fuzzy.json`](docs/plataforma/consultas/02-manuales-fuzzy.json) | Búsqueda tolerante a erratas (`tyre presure`) | `match` con `fuzziness: auto` y `highlight` sobre `enginex-manuales` → +10.000 fragmentos. |
| [`03-manuales-frase-slop.json`](docs/plataforma/consultas/03-manuales-frase-slop.json) | Frase aproximada `tire pressure monitoring` | `match_phrase` con `slop: 3` → 3.495 fragmentos. |
| [`04-manuales-prioridad-marca.json`](docs/plataforma/consultas/04-manuales-prioridad-marca.json) | Priorizar Mazda CX-5 al buscar `engine oil` | `bool` (`must` + `should` con `boost`, `minimum_should_match: 1`). |
| [`05-scraping-por-dia.json`](docs/plataforma/consultas/05-scraping-por-dia.json) | Ejecuciones del scraper, filas y errores por día | `date_histogram` sobre `@timestamp` + subagregaciones `terms`, `avg`, `sum`. |
| [`06-chatbot-uso.json`](docs/plataforma/consultas/06-chatbot-uso.json) | Consultas recibidas por día, marca y percentiles de latencia | `date_histogram` sobre `fecha` + `terms` + `percentiles` (50 y 95) de `tiempo_respuesta_ms`. |
| [`07-catalogo-carroceria-potencia.json`](docs/plataforma/consultas/07-catalogo-carroceria-potencia.json) | Distribución de potencia por carrocería | `terms` sobre `bodyType` + `stats` de `enginePowerBhp` (38 SUV, 10 Sedán). |
| [`08-manuales-paginacion.json`](docs/plataforma/consultas/08-manuales-paginacion.json) | Recorrido paginado sin duplicados | `_source` filtrado, `sort` determinista y `search_after`. |

Detalle completo y salidas reales: [docs/plataforma/consultas/README.md](docs/plataforma/consultas/README.md)

#### Kibana, Metricbeat, alertas y alta disponibilidad

- **Métricas (Metricbeat):** [`metricbeat-local.yml`](config/elk/metricbeat/metricbeat-local.yml) y [`config/elk/metricbeat/`](config/elk/metricbeat/metricbeat.yml) recogen CPU, memoria, disco y red (`system`), además del estado de nodos de Elasticsearch, Kibana y Logstash hacia `metricbeat-*`.
- **Dashboards en Kibana (`http://127.0.0.1:5601` → Analytics → Dashboards):** se crean con `crear_data_views.sh` + `crear_dashboards.py` o importando [`enginex-dashboards.ndjson`](config/elk/kibana/saved_objects/enginex-dashboards.ndjson):
  - `[ENGINEX] Datos`: vehículos por marca, combustible, potencia media por carrocería, ejecuciones y errores de scraping.
  - `[ENGINEX] Operación`: CPU, memoria, disco, tráfico de red por host y nodos de Elasticsearch.
  - `[ENGINEX] Chatbot`: consultas por día, estado, marcas/modelos más consultados, preguntas frecuentes, latencia media y percentil 95.
- **Alertas ([`crear_alertas.sh`](scripts/plataforma/crear_alertas.sh)):** define el conector de índice `enginex-alertas` y 3 reglas evaluadas cada minuto: `EngineX - CPU alta` (`> 80%` 5 min), `EngineX - Disco lleno` (`> 85%` 5 min) y `EngineX - Sin logs de scraping` (`< 1` en 24 h). En el entorno local sin TLS quedan documentadas como bloqueadas hasta activar `XPACK_ENCRYPTEDSAVEDOBJECTS_ENCRYPTIONKEY` ([ver evidencia](docs/plataforma/evidencias/48/alertas-bloqueo.txt)).
- **Prueba de caída y redundancia (HA):** se detuvo individualmente `first-node`, `second-node` y `third-node` ([`scripts/plataforma/ha/estado.sh`](scripts/plataforma/ha/estado.sh)). En cada caso el clúster pasó a `yellow`, mantuvo los documentos del índice de manuales y las búsquedas disponibles, y volvió a `green` unos 30 s después de arrancar el nodo ([informe completo](docs/plataforma/ha-report.md)).

| Evidencias y guías (Erlaitz) | Enlace |
| --- | --- |
| Despliegue TLS y problemas | [despliegue.md](docs/plataforma/despliegue.md) · [problemas.md](docs/plataforma/problemas.md) |
| Kibana, Metricbeat y alertas | [kibana.md](docs/plataforma/kibana.md) · [metricbeat.md](docs/plataforma/metricbeat.md) · [alertas.md](docs/plataforma/alertas.md) |
| Clúster distribuido de 3 VMs | [cluster.md](docs/plataforma/cluster.md) · [cluster-instalacion.md](docs/plataforma/cluster-instalacion.md) |
| Informe HA y evidencias ejecutadas | [ha.md](docs/plataforma/ha.md) · [ha-report.md](docs/plataforma/ha-report.md) · [evidencias HA (49)](docs/plataforma/evidencias/49/estado-inicial.txt) · [evidencias Kibana (48)](docs/plataforma/evidencias/48/README.md) · [evidencias Metricbeat (47)](docs/plataforma/evidencias/47/test-system.txt) · [evidencias ILM (44)](docs/plataforma/evidencias/44/prueba-ilm.txt) |

---

### 3. Chatbot, RAG agéntico, API y evaluación (Mikel · PIA y MIA)

Documenta el diseño del asistente **Antonio Lobato**, la recuperación agéntica sobre Elasticsearch, la estrategia de inferencia local, la API REST, la comparativa de modelos, la evaluación automatizada y el análisis de riesgos, seguridad y sesgos.

- **Documentos técnicos de diseño y evaluación:** [Diseño del sistema ChatBot (MIA)](docs/diseno-chatbot.md) · [Evaluación, riesgos, seguridad y sesgos (MIA)](docs/evaluacion-asistente.md)

#### PIA · Búsqueda en manuales y RAG agéntico

1. **Preparación e indexación ([`loader.py`](rag/loader.py), [`chunking.py`](rag/chunking.py), [`limpieza_imagenes.py`](rag/limpieza_imagenes.py), [`indexar_manuales.py`](rag/indexar_manuales.py)):**
   - Extrae texto limpio e imágenes deduplicadas por SHA-256 desde los PDFs y los trocea en fragmentos de hasta **800 caracteres con 100 de solape** en Markdown.
   - `d1-2B` filtra imágenes decorativas en GPU por lotes (384 por tanda), conservando diagramas e iconos útiles y registrando las aprobadas en `data/images/verificadas.csv`.
   - `LocalEmbedder` ([`modelos_embeding/embedder.py`](modelos_embeding/embedder.py)) genera vectores normalizados con `google/embeddinggemma-300m` (768 dimensiones) y los indexa en `enginex-manuales`.
2. **Detección de contexto y traducción ([`conversacion.js`](Web/static/conversacion.js) y [`rag/asistente/llm.py`](rag/asistente/llm.py)):**
   - Las peticiones de catálogo (`«Lístame los modelos de Audi»`) se resuelven sobre `/catalogo`.
   - Para consultas técnicas, el chat envía el mensaje a `POST /chat/interpretar`, donde el LLM extrae marca, modelo y año contra el catálogo real; si hay varios años disponibles devuelve `ElegirAnio` para evitar mezclar generaciones.
   - `consulta_en_ingles` reescribe la pregunta del usuario en inglés técnico conservando la intención exacta y la referencia al turno anterior (`anterior`).
3. **Recuperación estándar vs. modo agéntico ([`busqueda.py`](rag/asistente/busqueda.py) y [`agente.py`](rag/asistente/agente.py)):**
   - **Modo estándar (`POST /chat/respuesta`):** vectoriza la consulta en inglés y ejecuta `script_score` (`cosineSimilarity + 1.0`) con filtro booleano estricto (`make`, `model`, `year`) y `collapse` por `document_page` (con opción híbrida RRF). Luego `ampliar_contexto` recupera el resto de la página para no cortar procedimientos.
   - **Modo agéntico (`POST /chat/agente` o CLI `--agente`):** bucle con límite `max_pasos = 4` donde el LLM decide en cada iteración entre 4 herramientas sobre Elasticsearch (`busqueda_semantica`, `busqueda_palabras_clave`, `filtro_fecha_fuente`, `agregacion_catalogo`) o `finalizar`, con respaldo híbrido si no obtiene resultados y devolviendo la `traza` completa de pasos y duraciones.
4. **Contexto, citas, imágenes y explicabilidad ([`rag/api.py`](rag/api.py)):**
   - `construir_contexto` numera los fragmentos (`[1]`, `[2]`...) junto con su archivo y página PDF, y `_preparar_imagenes` adjunta hasta 4 imágenes reales de esas páginas en Base64 al modelo multimodal.
   - `responder_con_fuentes` fuerza salida JSON estricta (`json_schema` con `respuesta` y `fuentes`) y valida en código que los índices existan; si no hay respaldo suficiente devuelve `sin_evidencia`.
   - Cada respuesta expone `estado`, `fuentes` (`manual`, `pagina`, `url` al PDF `#page=N`, `fragmento`, `puntuacion` e `imagenes`), `traza` y `tiempo_respuesta_ms` (guardado en `enginex-historial` para Kibana).

#### PIA · Estrategia de inferencia local

- **Fase 1 · Procesamiento de documentos:** vectorización local con `google/embeddinggemma-300m` en CUDA/CPU desde caché local (`HF_HUB_CACHE=modelos/embeding`) y clasificación visual por lotes en GPU con `d1-2B` (`limit=1` en Prefect para proteger la VRAM).
- **Fase 2 · Generación con LLM:** inferencia local en GGUF con `llama-server` (`llama-b13141` en [`rag/asistente/servidor_llama.py`](rag/asistente/servidor_llama.py)) usando **`Qwen4-35B-A3B-UD-Q4_K_XL`** (`--ctx-size 8192`, `--reasoning-budget 0`, soporte multimodal vía `-mmproj.gguf`). Para no bloquear la GPU de forma permanente, `rag/api.py` precarga el modelo al detectar actividad (`/chat/ping`) y **libera automáticamente tanto el embedder como `llama-server` tras `120 s` de inactividad** (`TIMEOUT_INACTIVIDAD_S`).

#### PIA · Web y API del asistente

La web Flask reenvía las llamadas del navegador desde `/api/chat/*` y `/api/videollamada/*` ([`Web/app.py`](Web/app.py)) hacia FastAPI (`http://127.0.0.1:8000`, documentación interactiva en [`/docs`](http://127.0.0.1:8000/docs)). En Docker, la Web se abre en `http://127.0.0.1:8086`; si Flask corre en el anfitrión, usa `http://127.0.0.1:8085`.

| Endpoint FastAPI | Uso |
| --- | --- |
| `GET /catalogo` | Lista coches del CSV y manuales disponibles filtrando por marca o pregunta. |
| `GET /chat/anios?marca=Mazda&modelo=CX-30` | Consulta los años con manual indexado en Elasticsearch. |
| `POST /chat/interpretar` | Extrae marca, modelo, año e intención de pregunta mediante el LLM. |
| `POST /chat/respuesta` | Responde en castellano con citas, imágenes, puntuación y latencia (registra en `enginex-historial`). |
| `POST /chat/agente` | Ejecuta el bucle agéntico (`max_pasos = 4`) y devuelve también la `traza` de herramientas. |
| `POST /chat/ping` · `POST /chat/cargar` · `POST /chat/descargar` | Controlan la carga bajo demanda y liberación de VRAM del embedder y `llama-server`. |
| `POST /preguntas` · `GET /historial?limite=20` | Registra consultas en `enginex-historial` y lee las últimas entradas guardadas. |
| `/conversaciones` (`GET`, `PUT`, `DELETE`) | Gestiona conversaciones por sesión del navegador (`X-Chat-Session` UUID). |
| `POST /videollamada/consultar` | Transcribe audio con `Qwen3-ASR-1.7B`, analiza el frame de cámara y devuelve texto y voz (`TTS_API_URL`, `s2-pro`). |

Ejemplo reproducible de consulta directa a la API (y su modo agéntico):

```sh
curl -fsS http://127.0.0.1:8000/chat/respuesta \
  -H 'Content-Type: application/json' \
  -d '{"pregunta":"¿Qué supervisa el TPMS?","marca":"Mazda","modelo":"CX-30","anio":2026,"anterior":""}'

curl -fsS http://127.0.0.1:8000/chat/agente \
  -H 'Content-Type: application/json' \
  -d '{"pregunta":"¿Qué supervisa el TPMS?","marca":"Mazda","modelo":"CX-30","anio":2026,"anterior":""}'
```

Evidencias guardadas de ejecución real: [petición TPMS](docs/evidencias/tpms-peticion.json) · [respuesta con cita p.219 e imagen](docs/evidencias/tpms-respuesta.json) · [registro de ejecución](docs/evidencias/tpms-ejecucion.txt) · [traza de repetición](docs/evidencias/tpms-traza.json).

#### MIA · Comparativa de modelos, evaluación y riesgos

**1. Recuperación (Embeddings):**
El repositorio conserva la comparativa inicial de 10 preguntas sobre 4 manuales ([`docs/models-comparison.md`](docs/models-comparison.md)) y el **benchmark automatizado sobre 1.000 preguntas** ([`modelos_embeding/benchmark/resultadosbenchmarks.csv`](modelos_embeding/benchmark/resultadosbenchmarks.csv)):

| Métrica (1.000 preguntas) | `embeddinggemma-300m` | `MiniLM-L12-v2` | `Qwen3-Embedding-8B` |
| --- | :---: | :---: | :---: |
| **Recall@3** | 0,6140 | 0,4380 | **0,7120** |
| **MRR@3** | 0,5022 | 0,3365 | **0,5868** |
| **VRAM media** | 4,78 GB | **0,69 GB** | 23,43 GB |
| **Tiempo total** | 1.863,20 s | **173,05 s** | 11.542,38 s |

Se eligió **`google/embeddinggemma-300m`** como embedder por defecto en [`embedder.py`](modelos_embeding/embedder.py) porque mejora sustancialmente el `Recall@3` respecto a MiniLM (`0,6140` frente a `0,4380`) manteniendo un consumo asumible (`4,78 GB` frente a `23,43 GB` de Qwen3-8B), compensando la granularidad del corte mediante `ampliar_contexto` y el modo agéntico.

**2. Generación de respuestas (Chat sobre 1.005 evaluaciones cruzadas):**
Resultados registrados en [`modelos_chat/benchmark/resultados.csv`](modelos_chat/benchmark/resultados.csv):

| Métrica | `Qwen4-35B-A3B-UD-Q4_K_XL` | `inkling-2-mini` | `qwen3.8-27b` |
| --- | :---: | :---: | :---: |
| **% correctas (2)** | **93,63% (941/1.005)** | 92,14% (926/1.005) | 87,86% (883/1.005) |
| **% no lo sabe / abstención (1)** | 6,37% (64/1.005) | 6,17% (62/1.005) | 8,96% (90/1.005) |
| **% alucinación / incorrectas (0)** | **0,00% (0/1.005)** | 1,69% (17/1.005) | 3,18% (32/1.005) |
| **Comprensión media** | **2,86 / 3** | 1,83 / 3 | 1,31 / 3 |
| **Velocidad / VRAM pico** | **112,82 tok/s** · 23,00 GB | 82,82 tok/s · **16,05 GB** | 37,91 tok/s · 16,97 GB |

Se eligió **`Qwen4-35B-A3B-UD-Q4_K_XL`** como modelo principal por lograr **0,00% de alucinaciones** (100% sin alucinar), la mejor comprensión (`2,86 / 3`) y mayor throughput (`112,82 tok/s`).

**3. Clasificación visual de imágenes (`modelos_decision/benchmark/`):**
Sobre 323 imágenes etiquetadas manualmente, **`d1-2B`** en lotes por GPU obtuvo **317/323 aciertos**, **0 falsos positivos**, **3,58 GB** de VRAM media y **7,13 s** totales (`0,022–0,024 s/img`), frente a `Clef Flash` (318/323, 17,75 GB, 43,32 s) y `d1-Omni-2B` (311/323). Ver [guía del benchmark](modelos_decision/benchmark/como_funciona.md).

**4. Pruebas de regresión, riesgos, seguridad e IA responsable:**
- El script [`rag/evaluar_respuestas.py`](rag/evaluar_respuestas.py) ejecuta 8 preguntas fijas (6 con página esperada en Mazda y Audi y 2 casos trampa sin evidencia, como cambiar los frenos o el precio de reventa del CX-30) para validar la cita exacta y la abstención (`SIN_EVIDENCIA`).
- El análisis completo de causas de error, **riesgos y privacidad** (seguridad vial, RGPD con UUID hasheado SHA-256 en sesiones y sin guardar audio/vídeo tras ASR, propiedad intelectual), **seguridad del sistema** (validación Pydantic, esquema JSON estricto, control de path traversal, puertos en `127.0.0.1`) y **sesgos e IA responsable** (sesgo de cobertura y unidades imperiales/métricas) está detallado en [docs/evaluacion-asistente.md](docs/evaluacion-asistente.md).

## Documentación detallada

- [Funcionamiento de EngineX](documentacion.md)
- [Diseño del pipeline de datos](docs/diseno-pipeline-sbd.md)
- [Diseño del asistente Antonio Lobato](docs/diseno-chatbot.md)
- [Evaluación, riesgos, seguridad y sesgos](docs/evaluacion-asistente.md)
- [Guía de la plataforma Elastic](docs/plataforma/README.md), con procedimientos de [despliegue](docs/plataforma/despliegue.md), [Kibana](docs/plataforma/kibana.md), [consultas](docs/plataforma/consultas/README.md) y [alta disponibilidad](docs/plataforma/ha.md)
- [Guía de modelos locales](modelos/README.md)
- [Interfaz web](Web/README.md)

## Autores

- Oier — [@Oierstg](https://github.com/Oierstg)
- Erlaitz Alonso — [@3rlaitz](https://github.com/3rlaitz)
- Mikel Garcia — [@Miikeel16](https://github.com/Miikeel16)
