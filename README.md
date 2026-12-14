# EngineX · Antonio Lobato

> El Compose por defecto corresponde al entorno local. Para seguir las instrucciones de la plataforma con TLS, ejecuta desde la raiz:
> `export COMPOSE_FILE=docker-compose.plataforma.yml COMPOSE_PROJECT_NAME=enginex-plataforma`.
> La plataforma usa las variables de `.env.example` y un proyecto con volumenes propios. Usa los puertos en un entorno donde esten libres.

EngineX combina un catálogo web de vehículos con **Antonio Lobato**, un
asistente local para consultar manuales. Puedes preguntar en castellano,
continuar la conversación, revisar la página citada e iniciar una videollamada
con cámara y micrófono. La aplicación también incluye un proceso de ingesta
orquestado para descargar, fragmentar e indexar manuales.

## Cómo funciona

```mermaid
flowchart TD
    A["PDF y CSV"] --> B["Extracción y fragmentación"]
    B --> C["Markdown e imágenes"]
    C --> D["MiniLM e indexador"]
    D --> E["Índice de manuales en Elasticsearch"]
    B --> F["Kafka → Polars → PostgreSQL"]
    G["Pregunta en la web"] --> H{"Reglas del chat"}
    H -->|Catálogo| I["API: consulta CSV y manuales disponibles"]
    H -->|Manual| J["Completa marca, modelo y año"]
    J --> K["API: Qwen prepara la consulta en inglés"]
    K --> L["MiniLM convierte la consulta en un vector"]
    L --> M["Elasticsearch filtra por coche y recupera fragmentos"]
    E --> M
    M --> N["Qwen redacta en castellano"]
    N --> O["Web: respuesta, citas e imágenes disponibles"]
    I --> O
```

### Preparación de los documentos

1. [`loader.py`](rag/loader.py) extrae el texto y las imágenes por página de los PDF en
   `data/docs/<marca>/` y lee los registros de los CSV de `data/csv/`.
2. [`chunking.py`](rag/chunking.py) divide el texto en fragmentos de hasta
   800 caracteres con 100 de solape por defecto. El solape conserva parte del
   texto anterior para mantener el contexto al cortar.
3. [`run_chunking.py`](rag/run_chunking.py) guarda los fragmentos en
   `data/markdown/` con su identificador, documento y página del PDF o fila del
   CSV. Las imágenes quedan en `data/images/<marca>/<modelo>/`. El nombre
   incluye una huella de la imagen para reutilizar la misma copia dentro del
   modelo y conservar las referencias desde cada página.
4. [`indexar_manuales.py`](rag/indexar_manuales.py) usa MiniLM para convertir
   los fragmentos de los manuales en vectores y los guarda en Elasticsearch
   junto con los datos del coche y la página de origen.

### Del mensaje a la respuesta

- [El código del chat](Web/static/conversacion.js) distingue con reglas las
  peticiones de catálogo, como «Lístame los modelos de Audi». Para las preguntas
  de manual, usa el coche recordado en la conversación y pide los datos que
  falten. Al mencionar otro coche, puede repetir la última consulta con ese
  vehículo. Si hay manuales de varios años, permite elegir.
- La web Flask reenvía la consulta a [la API del asistente](rag/api.py).
  [La búsqueda](rag/retrieval_chat.py) usa Qwen para preparar la consulta en
  inglés, MiniLM para convertirla en un vector y Elasticsearch para compararla
  con los fragmentos filtrados por marca, modelo y año.
- Qwen redacta directamente en castellano a partir de los fragmentos. La web
  muestra la página citada y, cuando están disponibles, imágenes extraídas de
  esa página. Si los fragmentos no bastan, muestra un aviso.
- [Las conversaciones](rag/conversaciones.py) se guardan en Elasticsearch por
  sesión del navegador. La web permite reabrirlas, continuar con el mismo coche
  y borrarlas.
- El catálogo lista marcas y modelos disponibles. Las consultas sobre potencia
  se ordenan con las cifras que existan en los CSV.
- La videollamada captura audio y una imagen de la cámara. Qwen3-ASR transcribe
  el audio en local y el asistente puede devolver voz mediante el servicio TTS.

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

Se necesita Docker Compose y un entorno Python `.venv` con las dependencias de
`rag/`. El repositorio incluye `Web/requirements.txt` para Flask. Para el
PostgreSQL local de la web también hacen falta los ejecutables de PostgreSQL
(`pg_config` o `ENGINEX_POSTGRES_BIN`). En Linux, Elasticsearch requiere
`vm.max_map_count >= 262144`.

Los manuales, imágenes y pesos se preparan en el equipo donde se ejecuta
EngineX. Consulta [las carpetas de los modelos](modelos/README.md) y elige
el motor que corresponda a tu copia antes de arrancar la API.

### 1. Arrancar los servicios de datos

Desde la raíz, para arrancar los servicios que no dependen de ngrok:

```sh
docker compose up -d postgres kafka prefect first-node second-node third-node kibana logstash metricbeat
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

Activa el entorno Python del proyecto. Si ya tienes los Markdown en
`data/markdown`, crea o actualiza el índice de Elasticsearch. La dirección
por defecto es `http://127.0.0.1:9201`.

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
cambiar las entradas del indexador. Comprueba que el Markdown del manual tiene
las referencias de página y que las imágenes referenciadas existen. Puedes
comprobar cuántos fragmentos tiene el índice con
`curl -fsS http://127.0.0.1:9201/enginex-manuales/_count`.

### 3. Arrancar la API y la web

En la raíz del proyecto, abre una terminal y carga el entorno:

```sh
source .venv/bin/activate
source modelos/entorno.sh
```

- **Versión con Ollama.** Si el script define `OLLAMA_HOST`, inicia
  `ollama serve` en otra terminal con el mismo script cargado y comprueba
  mediante `ollama list` que está disponible `qwen3.8:27b`.
- **Versión con llama.cpp.** Si el script define `LLAMA_MODEL_PATH`, comprueba
  que existen el GGUF configurado y `llama-server` en
  `modelos/programas/llama.cpp/`. La API inicia ese servidor local al cargar el
  modelo. En esta versión, los pesos de chat están en `modelos/chat/`.

Arranca FastAPI en la terminal de la raíz:

```sh
python -m uvicorn rag.api:app --host 127.0.0.1 --port 8000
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

Abre el [asistente web](http://127.0.0.1:8085/asistente). Si Flask se ejecuta
en el clúster, reenvía el puerto `8085` a tu equipo desde la vista **Puertos**
de VS Code Remote SSH y abre la dirección local que indique VS Code.

1. Escribe «Lístame los modelos de Audi». Si Audi está disponible en los datos,
   el chat debe devolver la lista sin pedir un vehículo.
2. En un chat nuevo escribe «¿Qué supervisa el TPMS?» y responde «Mazda CX-30
   de 2026» cuando pida el coche. Con el manual de la prueba, la respuesta
   esperada es que supervisa la presión de los neumáticos y la cita esperada
   es la página 219 del PDF.
3. Para comprobar un caso sin respuesta, pregunta cómo cambiar los frenos.
   En las pruebas de este manual se recuperaron advertencias sobre los frenos
   y el chat avisó de que esas páginas no explicaban el procedimiento.

Si el catálogo funciona y el chat muestra «No se pudo preparar la búsqueda en
inglés», revisa el modelo de chat. Comprueba que la API se inició con el
entorno de la versión que estás usando, que los pesos están disponibles y
que el motor local puede cargarlos. Revisa la salida de la terminal de FastAPI.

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
directamente sin mantener los workers, ejecuta el flujo. Sigue el paso de [carga de manuales](#2-cargar-los-manuales-en-elasticsearch).
Cuando cambie el catálogo y esté en marcha PostgreSQL local de Web, sincroniza
esa base con `python -m rag.actualizar_web`.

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
principales son los siguientes. El navegador usa las rutas `/api/chat/…` de
Flask, que reenvía las peticiones a FastAPI. El ejemplo de abajo llama
directamente a FastAPI para comprobar la respuesta y sus fuentes.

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

Prueba del TPMS desde la web: [petición](docs/evidencias/tpms-peticion.json),
[respuesta con la página citada](docs/evidencias/tpms-respuesta.json) y
[registro de ejecución](docs/evidencias/tpms-ejecucion.txt).
La [traza de una repetición de la consulta](docs/evidencias/tpms-traza.json)
recoge la pregunta en inglés, los filtros enviados, las páginas recuperadas
y la fuente citada.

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

## Plataforma de datos

La configuración de Elasticsearch, Logstash, Kibana y Metricbeat, los scripts de
carga y las evidencias de ejecución están en
[docs/plataforma/](docs/plataforma/README.md). Allí encontrarás:

- [la guía de despliegue](docs/plataforma/despliegue.md) y
  [los problemas habituales](docs/plataforma/problemas.md);
- [la seguridad y las API keys](docs/plataforma/seguridad.md);
- [los pipelines de Logstash](docs/plataforma/logstash.md), las
  [plantillas](docs/plataforma/mappings.md) y [las políticas ILM](docs/plataforma/ilm.md);
- [los dashboards de Kibana](docs/plataforma/kibana.md) y
  [las alertas](docs/plataforma/alertas.md);
- [Metricbeat](docs/plataforma/metricbeat.md) y el
  [informe de alta disponibilidad](docs/plataforma/ha-report.md);
- [el clúster distribuido de tres VMs](docs/plataforma/cluster.md) y su
  [guía de instalación](docs/plataforma/cluster-instalacion.md).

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

Estas pruebas de generación se hicieron con Ollama. Los tiempos de Inkling y
Qwen se midieron con los fragmentos ya recuperados. Para configurar el motor
y los pesos de tu versión, consulta
[el arranque de la API](#3-arrancar-la-api-y-la-web).

### Clasificación de imágenes

Probamos qué modelos distinguen imágenes útiles de los manuales con 323
ejemplos etiquetados. **Clef Flash** acertó 318/323, **d1-2B** acertó 317/323 y
**d1-Omni-2B** acertó 311/323. d1-2B tardó 0,052 s por imagen en GGUF, frente a
0,133 s de Clef Flash. Estos modelos se probaron para la limpieza de imágenes.
[Guía del benchmark de imágenes](modelos_decision/benchmark/como_funciona.md)

## Evaluación

En la ronda documentada, el asistente **recuperó y citó la página esperada
en las seis preguntas que tenían una** entre las pruebas de Mazda y Audi. Las dos preguntas de Mazda sin
evidencia mostraron el aviso. La demo consultaba el índice compartido de Mazda.
Audi se evaluó con un índice aparte que contenía manuales del A3 y del Q4 e-tron
de 2026. Desde el navegador, las dos consultas posteriores a la primera
tardaron **3,0 y 3,9 s**. La primera tardó **12,6 s**.

Las citas se revisaron contra el PDF. La muestra cubre dos marcas y preguntas en inglés.
[Resultados, límites y riesgos](docs/evaluacion-asistente.md)
