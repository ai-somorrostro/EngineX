# EngineX · Antonio Lobato

EngineX combina un catálogo web de vehículos con **Antonio Lobato**, un
asistente local para consultar manuales. Puedes preguntar en castellano,
continuar la conversación, revisar la página citada e iniciar una videollamada
con cámara y micrófono. La aplicación también incluye un proceso de ingesta
orquestado para descargar, fragmentar e indexar manuales.

## Cómo funciona

```mermaid
flowchart TD
    A["Fuentes: PDF y fichas CSV"] --> B["Scraper / carga local"]
    B --> C["Prefect: fragmentación e imágenes"]
    C --> D["Markdown + imágenes"]
    D --> E["Indexador de manuales"]
    E --> F["Elasticsearch 9.5.5"]
    C --> G["Kafka: rag-chunks"]
    G --> H["Polars + PostgreSQL"]
    I["Pregunta en castellano"] --> J["Flask: catálogo y chat"]
    J --> K["FastAPI: API de Antonio"]
    K --> L["Qwen traduce la consulta"]
    L --> F
    F --> M["MiniLM recupera páginas"]
    M --> N["Qwen responde con fuentes"]
    N --> J
```

- **Documentos.** Los PDF van en `data/docs/<marca>/` y los CSV en
  `data/csv/`. El proceso genera Markdown por marca y conserva la página del PDF
  o la fila del CSV, además del identificador y la fuente de cada fragmento.
  Por defecto, corta el texto en bloques de 800 caracteres con 100 de solape.
- **Imágenes.** Se guardan en `data/images/<marca>/<modelo>/`. El proceso guarda
  una sola copia de cada imagen repetida dentro del mismo modelo y conserva las
  referencias desde las páginas donde aparece. Puedes verlas al abrir el PDF.
- **Búsqueda.** Qwen 3.8 de 27B prepara la pregunta en inglés. MiniLM la
  convierte en un vector y Elasticsearch recupera páginas del manual filtrando
  por marca, modelo y año.
- **Respuesta.** Qwen lee los fragmentos originales y redacta directamente en
  castellano conservando las citas. Si las páginas consultadas no dan para
  responder, el chat muestra un aviso.
- **Interfaz.** La aplicación Flask de `Web/` ofrece el catálogo y el chat.
  Escribe primero tu pregunta; Antonio pide el coche cuando haga falta y
  recuerda el vehículo durante la conversación. Si cambias de coche, puede
  repetir la última consulta para el nuevo vehículo. Si hay varios años,
  permite elegir uno.
- **Conversaciones.** Puedes crear, reabrir y borrar chats. Se guardan en
  Elasticsearch y se asocian a una sesión del navegador.
- **Respuestas visuales.** Los procedimientos aparecen como pasos numerados.
  Si hay imágenes extraídas de una página citada, el chat muestra una
  selección de esa página.
- **Catálogo.** Puedes pedir «Lista los modelos de Audi» sin rellenar el
  vehículo. «Lístame los 10 coches con más potencia de Mazda» ordena los
  modelos con cifras de potencia en el CSV. Audi tiene manuales disponibles,
  pero el catálogo todavía carece de datos de potencia para esa marca.
- **Videollamada.** La página `/videollamada` captura audio y una imagen de la
  cámara. Qwen3-ASR transcribe localmente, el asistente consulta el manual y
  responde con voz si está disponible el servicio TTS configurado.


## Dónde está cada cosa

| Carpeta | Qué contiene |
| --- | --- |
| `Web/` | Catálogo Flask, interfaz del asistente, videollamada y proxy a la API. |
| `rag/` y `embeddings/` | Scraper, Prefect, fragmentación, Kafka, API, búsqueda y ASR. |
| `data/` | Manuales, CSV, Markdown e imágenes de los manuales. |
| `config/` y `docker-compose.yml` | Configuración de Elasticsearch, Kibana, Logstash y servicios de datos. |
| `rag/sql/` | Esquema y consultas de PostgreSQL para los datos ingeridos desde Kafka. |
| `docs/` y `Reto/` | Evaluaciones, comparativas y material del reto. |

## Puesta en marcha local

Se necesita Docker Compose, un entorno Python del proyecto con las dependencias
de `rag/`, Ollama con el modelo `qwen3.8:27b` y acceso a los archivos y pesos
locales. El repositorio no incluye un manifiesto de dependencias Python para
`rag/`; `Web/requirements.txt` instala solo las dependencias de Flask. Para
arrancar la base local de Web también hacen falta ejecutables de PostgreSQL
(`pg_config`, o configura `ENGINEX_POSTGRES_BIN`). Los manuales, imágenes y
pesos no se distribuyen en Git. Elasticsearch usa `vm.max_map_count >= 262144`
en Linux.

### 1. Arrancar los servicios de datos

Desde la raíz, para arrancar los servicios que no dependen de ngrok:

```sh
docker compose up -d postgres kafka prefect first-node second-node third-node kibana logstash
docker compose ps
curl "http://127.0.0.1:9200/_cluster/health?wait_for_status=yellow&timeout=60s"
```

Los nodos Elasticsearch 9.5.5 usan volúmenes `elasticsearch9_*` nuevos. No
reutilices los volúmenes antiguos de Elasticsearch 8.17. Un clúster nuevo
necesita al menos dos de los tres nodos para elegir master; normalmente se
arrancan los tres. Kibana depende de los tres nodos y Logstash de Kafka y de
los tres nodos. `depends_on` determina el orden de arranque, pero no espera a
que cada dependencia esté lista para aceptar conexiones.

`docker compose up -d` sin nombres arranca también ngrok. Para ello, define
`NGROK_AUTHTOKEN` en un `.env` local en la raíz; no compartas ni subas ese
secreto. Ngrok expone el catálogo web local en el puerto 8085, así que úsalo
solo cuando quieras publicar intencionadamente la demo.

| Servicio | Dirección local |
| --- | --- |
| Elasticsearch `first-node` | `http://127.0.0.1:9200` |
| Elasticsearch `second-node` | `http://127.0.0.1:9201` |
| Elasticsearch `third-node` | `http://127.0.0.1:9202` |
| Kibana | `http://127.0.0.1:5601` |
| Logstash HTTP input / API | `http://127.0.0.1:8080` / `http://127.0.0.1:9600` |
| Prefect | `http://127.0.0.1:4200` |
| Kafka (cliente del host) | `localhost:9092` |

El Elasticsearch del Compose de desarrollo tiene la seguridad desactivada y
está pensado para uso local. No expongas directamente sus puertos.

### 2. Cargar los manuales en Elasticsearch

Los comandos Python usan `http://127.0.0.1:9201` por defecto. Si los Markdown
ya están en `data/markdown`, crea o actualiza el índice así:

```sh
python -m rag.indexar_manuales
```

Si partes de PDF y CSV, colócalos en `data/docs/<marca>/` y `data/csv/`, y
ejecuta primero:

```sh
python -m rag.run_chunking --no-kafka
python -m rag.indexar_manuales
```

`--no-kafka` genera Markdown e imágenes sin publicar fragmentos. Para publicar
también los fragmentos al flujo Kafka, omite esa opción y asegúrate de que
Kafka esté disponible. Añade `--force` para volver a generar los Markdown
existentes o `--file ruta/al/manual.pdf` para procesar un solo documento.
`rag.indexar_manuales` ofrece `--markdown-dir`, `--url` y `--index` para
cambiar las entradas del indexador.

### 3. Arrancar la API y la web

En una terminal, arranca la API del asistente:

```sh
source .venv/bin/activate
uvicorn rag.api:app --host 127.0.0.1 --port 8000
```

En otra terminal, inicia el PostgreSQL **local de la aplicación Web**, importa
el catálogo y arranca Flask:

```sh
cd Web
source ../.venv/bin/activate
python -m pip install -r requirements.txt
bash postgres_local.sh
python importar_datos.py
python -m flask --app app run --host 127.0.0.1 --port 8085
```

Abre [http://127.0.0.1:8085](http://127.0.0.1:8085). Prueba «Lístame los
modelos de Audi» para el catálogo o pregunta «¿Qué supervisa el TPMS?» y
responde «Mazda CX-30 de 2026» cuando Antonio pida el vehículo. La respuesta
debe citar la página 219. Para cerrar PostgreSQL local:

```sh
bash postgres_local.sh stop
```

La base PostgreSQL local de `Web/` escucha por defecto en el puerto `55432` y
guarda los datos en `Web/.postgres-local`. Es independiente del servicio
PostgreSQL de Docker (puerto `5432`), que usa el consumidor Kafka. Las dos bases
no se sincronizan automáticamente. Si no existen aún los archivos del catálogo,
descárgalos o coloca el CSV y los PDF referenciados en `data/` antes de importar.

La página de videollamada está en
[http://127.0.0.1:8085/videollamada](http://127.0.0.1:8085/videollamada).
El navegador requiere permisos de cámara y micrófono y debe servir la página
desde localhost o HTTPS. El ASR busca Qwen3-ASR-1.7B en `ASR_MODEL_DIR` (por
defecto `modelos/audio-texto/Qwen3-ASR-1.7B`). La voz de
respuesta usa `TTS_API_URL` (por defecto `http://127.0.0.1:8010/v1/tts`); si el
TTS no está disponible, la API devuelve la respuesta como texto.

## Ingesta y automatizaciones

El scraper de Mazda obtiene manuales PDF, fichas técnicas y fotos desde las
fuentes públicas de Mazda USA, y actualiza `data/csv/mazda-catalogo.csv`:

```sh
python -m rag.scrapers.scrapermazda --anios 2024 2025 2026
```

Respeta las condiciones de uso de las fuentes y evita volver a descargar los
archivos que ya existen. El procesamiento de documentos usa Prefect: genera
Markdown e imágenes, publica fragmentos en el topic `rag-chunks` si Kafka está
habilitado y sincroniza el catálogo web al cambiar el CSV.

Para registrar e iniciar los workers de Prefect, el consumidor Kafka→Postgres
y los observadores de documentos:

```sh
python -m rag.automatizaciones
python -m rag.automatizaciones --stop
```

El comando de parada detiene esos procesos locales; no para Docker. El panel
de Prefect está en `http://127.0.0.1:4200`. Para procesar documentos
directamente sin mantener los workers, ejecuta el flujo. Si cambió el catálogo
y el PostgreSQL local de Web está en marcha, sincroniza también esa base:

```sh
python -m rag.run_chunking --no-kafka
python -m rag.actualizar_web
```

El consumidor de Kafka espera el topic `rag-chunks`, limpia y transforma los
mensajes con Polars y guarda documentos, fragmentos e imágenes en PostgreSQL.
Es un proceso continuo: normalmente lo inicia `rag.automatizaciones`; para
probarlo aparte, ejecuta `python -m rag.kafka_to_postgres` en una terminal y
déjalo activo mientras Kafka reciba mensajes. El esquema y ejemplos de
consultas están en `rag/sql/schema.sql` y
`rag/sql/queries.sql`. El pipeline de Logstash es independiente: recibe JSON
por Kafka en `enginex.documents` o por HTTP en el puerto 8080 y escribe el
índice `enginex-documents`; el índice de los manuales se llama
`enginex-manuales`.

## API del asistente

FastAPI publica documentación interactiva en
[http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs). Los endpoints
principales son:

| Endpoint | Uso |
| --- | --- |
| `GET /catalogo` | Lista coches y permite filtrar por marca o pregunta. |
| `GET /chat/anios?marca=Mazda&modelo=CX-30` | Consulta los años con manual disponible. |
| `POST /chat/respuesta` | Responde en castellano para el chat web. |
| `POST /preguntas` | Responde y guarda la consulta en el historial; si falta elegir año, devuelve las opciones. |
| `GET /historial?limite=10` | Lee las últimas consultas guardadas. |
| `/conversaciones` | Lista, abre, guarda o borra conversaciones del navegador. |
| `POST /videollamada/consultar` | Procesa audio e imagen y devuelve texto y, si está disponible, voz. |

Ejemplo de consulta conversacional:

```sh
curl -fsS http://127.0.0.1:8000/chat/respuesta \
  -H 'Content-Type: application/json' \
  -d '{"pregunta":"¿Qué supervisa el TPMS?","marca":"Mazda","modelo":"CX-30","anio":2026,"anterior":""}'
```

Los endpoints de conversaciones requieren la cabecera `X-Chat-Session` con un
UUID. La interfaz Flask la gestiona por el navegador. Las fuentes pueden
incluir enlaces al PDF y a las imágenes de la página citada.

## Operar los servicios Docker

Compose permite seleccionar servicios por nombre. Si no se especifica ninguno,
el comando afecta a todos los servicios del archivo (incluido ngrok al usar
`up`). Para arrancar solo los nodos uno a uno:

```sh
docker compose up -d first-node
docker compose up -d second-node
docker compose up -d third-node
```

El primer nodo puede quedarse esperando a que se una otro; un clúster nuevo
necesita al menos dos nodos para formar quórum. Para ver qué ocurre:

```sh
docker compose logs -f first-node
```

Pulsa `Ctrl+C` para salir de los logs; eso no detiene el contenedor. Para parar
solo el segundo nodo, por ejemplo, sin parar los demás:

```sh
docker compose stop second-node
```

Con tres nodos en ejecución, detener uno deja los otros dos con quórum. Si solo
había dos, detener uno deja el clúster sin quórum. Kibana y Logstash no se
detienen automáticamente al parar un nodo.

Comandos útiles para un servicio concreto:

```sh
docker compose start second-node      # Inicia un contenedor ya creado y parado
docker compose restart second-node    # Reinicia ese servicio
docker compose logs -f second-node    # Sigue sus logs
docker compose ps                     # Estado de todos los contenedores
docker compose ps second-node         # Estado de un servicio
```

Para parar todo el proyecto, sin eliminar los datos:

```sh
docker compose stop
```

Para volver a arrancarlo, usa `docker compose start` (contenedores ya creados)
o `docker compose up -d` (crea los que falten y los arranca).
`docker compose down` elimina contenedores y red, pero conserva los volúmenes.
**No uses `docker compose down -v` salvo que quieras borrar permanentemente los
datos** de PostgreSQL, Kafka, Prefect y Elasticsearch.

Compose no arranca ni detiene la API FastAPI, Flask ni el PostgreSQL local de
`Web/`: esos procesos se ejecutan en el anfitrión. Detén los servidores Flask
y FastAPI con `Ctrl+C`; para el PostgreSQL de Web ejecuta desde la raíz:

```sh
bash Web/postgres_local.sh stop
```

El Elasticsearch nativo de `stack/` está retirado; no lo arranques junto al
Compose porque comparten el puerto de Kibana `5601`.

## Modelos y resultados

### Búsqueda en los manuales

Probamos diez preguntas en cada idioma sobre cuatro manuales. Un acierto
significa que la página esperada aparece entre los cinco primeros resultados.

| Modelo | Parámetros | Español | Inglés |
| --- | ---: | ---: | ---: |
| **MiniLM multilingüe** | 117,7 M | 4/10 | 5/10 |
| multilingual-e5-base | 278,0 M | 3/10 | 5/10 |
| BGE-M3 | 567,8 M | 4/10 | 6/10 |
| Qwen3-Embedding-0.6B | 595,8 M | 3/10 | 5/10 |
| Qwen3-Embedding-8B | 7.567,3 M | 6/10 | 7/10 |

Qwen3-Embedding-8B obtuvo el mejor resultado al buscar en todos los manuales.
Al filtrar por el coche, **MiniLM acertó 9/10 en inglés** y Qwen3-Embedding-8B
obtuvo 8/10. Elegimos MiniLM por ese resultado y por su menor coste de cálculo.
[Comparativa de embeddings y comandos](docs/models-comparison.md)

### Generación de respuestas

| Modelo probado | Qué vimos |
| --- | --- |
| `qwen2.5:3b` | 5/6 citas esperadas y 1/2 avisos de falta de evidencia en la primera comparativa. |
| `qwen2.5vl:7b` | 6/6 citas y 2/2 avisos en esa misma comparativa. Fue el primer modelo del chat. |
| Inkling 2 Mini `UD-Q4_K_M` | Citó mejor las páginas de la pila del mando. Necesitó ajustes en Ollama y tardó 6,4 s de mediana, frente a 0,7 s de Qwen 2.5 VL, en una prueba aparte con los mismos fragmentos. Ambos acertaron las dos pruebas de imagen. |
| **`qwen3.8:27b`** | Modelo actual. En la pregunta sobre el cambio de aceite avisó de que faltaba el procedimiento. Su mediana fue de 1,63 s con el modelo cargado y los fragmentos ya recuperados. |

Qwen 3.8 se ejecuta con Ollama. MiniLM se descarga y cachea mediante
Sentence Transformers. Para el modelo ASR local, configura `ASR_MODEL_DIR`
con la ruta a los pesos Qwen3-ASR-1.7B.

### Clasificación de imágenes

Probamos qué modelos distinguen imágenes útiles de los manuales con 323
ejemplos etiquetados. **Clef Flash** acertó 318/323, **d1-2B** acertó 317/323 y
**d1-Omni-2B** acertó 311/323. d1-2B tardó 0,052 s por imagen en GGUF, frente a
0,133 s de Clef Flash. Estos modelos se probaron para la limpieza de imágenes.
[Guía del benchmark de imágenes](modelos_decision/benchmark/como_funciona.md)

## Evaluación

En la última ronda, **las seis preguntas con página esperada la recuperaron y
la citaron** entre las pruebas de Mazda y Audi. Las dos preguntas de Mazda sin
evidencia mostraron el aviso. La demo consultaba el índice compartido de Mazda.
Audi se evaluó con un índice aparte que contenía manuales del A3 y del Q4 e-tron
de 2026. Desde el navegador, las dos consultas posteriores a la primera
tardaron **3,0 y 3,9 s**. La primera tardó **12,6 s**.

Las citas se revisaron contra el PDF. La muestra cubre dos marcas y preguntas en inglés.
[Resultados, límites y riesgos](docs/evaluacion-asistente.md)
