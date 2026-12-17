# EngineX

**EngineX** es una plataforma web para explorar un catálogo de vehículos y consultar manuales de propietario. Su asistente, **Antonio Lobato**, responde en castellano con referencias a la página del manual y sus imágenes. El proyecto también incluye el pipeline de ingesta de datos y la infraestructura de búsqueda y observabilidad.

El proyecto reúne:

- Un catálogo de vehículos Mazda con fichas, manuales PDF e imágenes.
- Un asistente RAG local con búsqueda estándar y agéntica, citas a páginas y memoria de conversación.
- Una API FastAPI y una interfaz web Flask; la videollamada con ASR y TTS es opcional.
- Un pipeline de extracción y procesamiento con Prefect, Polars, Kafka y PostgreSQL.
- Un clúster Elasticsearch de tres nodos con Logstash, Metricbeat y dashboards de Kibana.

> El [despliegue del centro](docs/plataforma/centro.md) usa un clúster Elasticsearch con TLS en tres máquinas. Docker Compose arranca la aplicación y sus servicios auxiliares en g6-gpu.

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

- Docker Compose v2 en g6-gpu y acceso de red a las cuatro instancias del centro.
- **Entorno Python `.venv`** en la raíz (Python 3.10+, probado con 3.12) si vas a ejecutar scripts de ingesta, indexación o servicios en el anfitrión.
- **Modelos preparados en `modelos/`** (no incluidos en Git por tamaño):
  - Chat GGUF en `modelos/chat/`: `Qwen4-35B-A3B-UD-Q4_K_XL.gguf` y su proyector multimodal `Qwen4-35B-A3B-UD-Q4_K_XL-mmproj.gguf` (usado por `llama-server` en `modelos/programas/llama.cpp/llama-b13141`).
  - Embeddings en `modelos/embeding/`: caché local de `google/embeddinggemma-300m` (`HF_HUB_CACHE=modelos/embeding`).
  - Limpieza visual en `modelos/decision/d1-2B/`.
  - Videollamada (opcional): `Qwen3-ASR-1.7B` en `modelos/audio-texto/Qwen3-ASR-1.7B/` y `s2-pro` en `modelos/tts/s2-pro/` con `fish-speech`.
- **PostgreSQL cliente/servidor en el anfitrión** (`pg_config` o `ENGINEX_POSTGRES_BIN`) solo si arrancas la web fuera de Docker con `Web/postgres_local.sh`.

### 1. Arrancar la aplicación en g6-gpu

Elasticsearch, Kibana, Logstash y Metricbeat funcionan como servicios del sistema en las [cuatro máquinas del centro](docs/plataforma/centro.md). Las direcciones HTTPS, las claves locales y la CA pública se configuran con `.env`. El perfil de recuperación `legado-local` queda desactivado por defecto.

```sh
docker compose up -d postgres postgres-web kafka prefect api web
docker compose ps
curl -fsS 'http://127.0.0.1:8000/chat/anios?marca=mazda&modelo=cx-5'
```

En el Compose local, la web escucha en el contenedor por `8085` y se publica en el anfitrión como `http://127.0.0.1:8086`. La primera vez, carga el catálogo de vehículos en PostgreSQL:

```sh
docker compose exec web python importar_datos.py
```

Luego abre [`http://127.0.0.1:8086/`](http://127.0.0.1:8086/) o [`http://127.0.0.1:8086/asistente`](http://127.0.0.1:8086/asistente). Si el puerto `8086` está ocupado, cambia el puerto del anfitrión en `docker-compose.yml` y usa el nuevo en el navegador.

> La API en Docker se conecta a los servidores de inferencia del anfitrión mediante `host.docker.internal` (`LLAMA_SERVER_URL`, por defecto `http://host.docker.internal:11435`; TTS, por defecto `http://host.docker.internal:8010/v1/tts`). Puedes iniciar esos servidores con GPU en el anfitrión o usar la Opción B, donde la API gestiona `llama-server` bajo demanda.

> **Nota sobre `ngrok` y volúmenes:** `docker compose up -d` sin listar servicios levanta también `ngrok` (requiere `NGROK_AUTHTOKEN` en `.env` y expone el puerto `8085`). Los nodos Elasticsearch 9.5.5 usan volúmenes `elasticsearch9_*` nuevos; no reutilices volúmenes de la versión 8.17. Para parar sin perder datos usa `docker compose stop` o `docker compose down` (**no uses `docker compose down -v`** salvo que quieras borrar volúmenes). Para detener el PostgreSQL local de `Web/`, ejecuta `bash Web/postgres_local.sh stop`. El antiguo `stack/` nativo está retirado y comparte el puerto `5601`.

| Servicio | Dirección |
| --- | --- |
| Web en g6-gpu | `http://127.0.0.1:8086` |
| API FastAPI (Documentación Swagger) | `http://127.0.0.1:8000/docs` |
| Elasticsearch por HTTPS | 192.168.136.201, 192.168.136.217 y 192.168.136.203 en 9200 |
| Kibana | https://192.168.136.204:5601 |
| Logstash en g6-logstash-kibana | Solo en la interfaz local de esa máquina, 8080 para HTTP y 9600 para monitorización |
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
- Para verificar índice, permisos y recuentos ejecuta `.venv/bin/python scripts/plataforma/verificar_centro.py`.

### Comprobación rápida del sistema

En el modo Docker, abre [http://127.0.0.1:8086/asistente](http://127.0.0.1:8086/asistente); en el modo con la web en el anfitrión, usa el puerto `8085`:

Abre [http://127.0.0.1:8086/asistente](http://127.0.0.1:8086/asistente):
1. Escribe `«Lístame los modelos de Audi»` → debe listar los modelos disponibles sin pedir vehículo.
2. En un chat nuevo escribe `«¿Qué supervisa el TPMS?»` y responde `«Mazda CX-30 de 2026»` cuando pida el coche → debe citar la página **219** del PDF.
3. Pregunta cómo cambiar los frenos en ese mismo coche → debe avisar de que las páginas recuperadas no explican el procedimiento (`sin_evidencia`).

La videollamada está en [http://127.0.0.1:8086/videollamada](http://127.0.0.1:8086/videollamada) (requiere localhost o HTTPS para permisos de cámara/micrófono).

<details>
<summary>Resolución de problemas habituales</summary>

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

La [guía del centro](docs/plataforma/centro.md) documenta la instalación 9.5.5, la ingesta y las pruebas. Las [evidencias](docs/plataforma/evidencias/centro/) corresponden al clúster distribuido con TLS. Los [ocho ejemplos de búsqueda](docs/plataforma/consultas/) usan la clave de desarrollo. Para ejecutarlos desde g6-gpu utiliza `.venv/bin/python scripts/plataforma/consultas.py --limite 1`.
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
- [Guía de la plataforma Elastic en el centro](docs/plataforma/centro.md)
- [Guía de modelos locales](modelos/README.md)
- [Interfaz web](Web/README.md)

## Autores

- Oier — [@Oierstg](https://github.com/Oierstg)
- Erlaitz Alonso — [@3rlaitz](https://github.com/3rlaitz)
- Mikel Garcia — [@Miikeel16](https://github.com/Miikeel16)
