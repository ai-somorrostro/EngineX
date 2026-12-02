# EngineX · Antonio Lobato

Antonio Lobato es un asistente para consultar manuales de coches. Escribes una
pregunta en inglés, indicas el vehículo y el chat responde con una cita al
manual. Si el PDF está disponible, el enlace abre la página citada.

## Cómo funciona

```mermaid
flowchart LR
    A["Manuales PDF"] --> B["Fragmentos en Markdown"]
    B --> C["MiniLM y Elasticsearch"]
    D["Pregunta y vehículo"] --> C
    C --> E["Páginas relevantes"]
    E --> F["Qwen 3.8 de 27B"]
    F --> G["Respuesta y enlaces al PDF"]
```

- **Documentos.** Los PDF van en `data/docs/<marca>/` y los CSV en
  `data/csv/`. El proceso genera Markdown por marca y conserva la página del PDF
  o la fila del CSV, además del identificador y la fuente de cada fragmento.
  Por defecto, corta el texto en bloques de 800 caracteres con 100 de solape.
- **Imágenes.** Se guardan en `data/images/<marca>/<modelo>/`. El proceso guarda
  una sola copia de cada imagen repetida dentro del mismo modelo y conserva las
  referencias desde las páginas donde aparece. Puedes verlas al abrir el PDF.
- **Búsqueda.** MiniLM convierte la pregunta en un vector. Elasticsearch filtra
  por marca, modelo y año, ordena páginas por similitud y agrupa los fragmentos
  de la misma página. El índice del chat se construye con el texto de los PDF.
- **Respuesta.** Qwen recibe la pregunta y los fragmentos de texto. Usa más
  contexto de la primera página recuperada y cita las páginas que respaldan
  la respuesta. Si los fragmentos no explican lo que se pregunta, muestra un aviso.
- **Interfaz.** FastAPI entrega la respuesta y guarda la consulta en
  Elasticsearch. En la demo, si dejas el año vacío, el chat usa el único año
  disponible o te pide elegir entre varios. El selector está en la rama
  `feature/22-chat-year`.

## Probar el chat en el clúster

Desde Bash, con los servicios del clúster en marcha:

```bash
cd /home/g6/EngineX
source .venv/bin/activate
source modelos/entorno.sh
ollama list
python -m uvicorn rag.api:app --host 127.0.0.1 --port 8000
```

El archivo `modelos/entorno.sh` carga las rutas del clúster. En
`modelos/ollama/` está Qwen, en `modelos/huggingface/` está MiniLM y en
`modelos/decision/` están los pesos de las pruebas de imágenes. Si Ollama
del proyecto está parado, arráncalo en otra terminal con el mismo entorno
mediante `ollama serve`. Para descargar el modelo usa `ollama pull qwen3.8:27b`.

Reenvía el puerto **8000** en VS Code si estás conectado por SSH y abre
`http://127.0.0.1:8000/`. Prueba con **Mazda · CX-30 · 2026** y
`What does the TPMS monitor?`. La respuesta debe citar la página **219**.

Desde la terminal del clúster también puedes consultar el catálogo y probar
el chat. Para una pregunta sobre qué coches hay, la terminal usa el catálogo.
Para una pregunta sobre el coche, busca en su manual.

```bash
python -m rag.retrieval_chat --listar-coches
python -m rag.retrieval_chat --listar-coches audi
python -m rag.retrieval_chat
python -m rag.retrieval_chat --solo-fragmentos
```

`--traza` muestra qué herramienta se usó. `--hibrida` añade una búsqueda
por palabras clave y `--modelo-local` permite probar otro modelo de Ollama.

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

Qwen 3.8 se ejecuta en Ollama con un contexto de 8.192 tokens y sin el modo de
razonamiento. El chat le pasa texto. Los tiempos de generación se midieron en
pruebas distintas de los tiempos completos del navegador.

### Clasificación de imágenes

Probamos qué modelos distinguen imágenes útiles de los manuales con 323
ejemplos etiquetados. **Clef Flash** acertó 318/323, **d1-2B** acertó 317/323 y
**d1-Omni-2B** acertó 311/323. d1-2B tardó 0,052 s por imagen en GGUF, frente a
0,133 s de Clef Flash. Estos modelos se probaron para la limpieza de imágenes.
[Guía del benchmark de imágenes](modelos_decision/benchmark/como_funciona.md)

## Preparar documentos y servicios

Si partes de un entorno nuevo, usa Docker Compose para los servicios de datos.
En el clúster compartido puedes comprobar su estado con `docker compose ps`.

```bash
docker compose up -d
docker compose ps
curl -fsS 'http://127.0.0.1:9201/_cluster/health?wait_for_status=yellow&timeout=60s'
```

El Compose incluye Postgres, Kafka, Prefect y Elasticsearch, Kibana y Logstash
9.5.5. Para arrancar solo Elasticsearch usa
`docker compose up -d first-node second-node third-node`. Los tres nodos se
publican en 9200, 9201 y 9202. Los comandos Python usan **9201**. Kibana usa
5601 y Logstash usa 8080 para entrada HTTP y 9600 para su API. Kafka usa 9092
desde el anfitrión y `kafka:29092` dentro de Docker.

Arranca los tres nodos para conservar quórum. En Linux, Elasticsearch requiere
`vm.max_map_count` de al menos 262144. El Compose usa volúmenes
`elasticsearch9_*` para 9.5.5. Los volúmenes del clúster 8.17 quedan para esa
versión. Para detener o reanudar servicios conservando los datos, usa
`docker compose stop` y `docker compose start`, con el nombre del servicio
si solo quieres afectar a uno. Puedes consultar los mensajes con
`docker compose logs -f logstash`.

Cuando Elasticsearch esté disponible, prepara los Markdown e indexa los
manuales desde la raíz del proyecto:

```bash
python -m rag.run_chunking --no-kafka
python -m rag.indexar_manuales
```

En la preparación de documentos, `--file` permite procesar un único PDF o CSV,
`--force` regenera el Markdown y `--text-only` extrae solo el texto. El flujo
usa Prefect y, si habilitas la publicación, utiliza `KAFKA_BOOTSTRAP_SERVERS`
y `KAFKA_TOPIC`. Usa `--serve` para dejarlo escuchando en Prefect. El indexador
admite `--markdown-dir`, `--url` y `--index`. Su índice por defecto es
`enginex-manuales`.

## API e historial

| Ruta | Uso |
| --- | --- |
| `GET /` | Pantalla del chat. |
| `POST /preguntas` | Envía pregunta, marca, modelo y año. Devuelve respuesta, estado y fuentes. |
| `GET /historial?limite=10` | Últimas diez consultas. |
| `GET /docs` | Documentación interactiva de FastAPI. |

```bash
curl -fsS http://127.0.0.1:8000/preguntas \
  -H 'Content-Type: application/json' \
  -d '{"pregunta":"What does the TPMS monitor?","marca":"Mazda","modelo":"CX-30","anio":2026}'
```

Para cambiar la configuración de la API usa `OLLAMA_MODEL`, `MANUALES_DIR`,
`ELASTIC_URL`, `ELASTIC_INDEX` o `ELASTIC_HISTORY_INDEX`. Usa
`ELASTIC_API_KEY` si la instancia de Elasticsearch requiere una clave.

## Evaluación

En la última ronda, **las seis preguntas con página esperada la recuperaron y
la citaron** entre las pruebas de Mazda y Audi. Las dos preguntas de Mazda sin
evidencia mostraron el aviso. La demo consultaba el índice compartido de Mazda.
Audi se evaluó con un índice aparte que contenía manuales del A3 y del Q4 e-tron
de 2026. Desde el navegador, las dos consultas posteriores a la primera
tardaron **3,0 y 3,9 s**. La primera tardó **12,6 s**.

```bash
python -m rag.evaluar_respuestas --pagina-completa
python -m rag.evaluar_respuestas --pagina-completa --index enginex-evaluacion-audi
```

El guion mide la recuperación y las citas. También revisamos las respuestas
contra el PDF. Por ejemplo, en una prueba el texto del volante calefactable
citó la página correcta, pero omitió el encendido manual. Ampliar el texto de
la primera página recuperada ayudó a incluir ese paso. En esa comparativa,
añadir palabras clave mantuvo las mismas 5 de 6 citas esperadas. Después,
priorizar la expresión del manual «cruise control system» ayudó a recuperar
la página del control de crucero del Audi A3.
[Resultados, límites y riesgos](docs/evaluacion-asistente.md)
