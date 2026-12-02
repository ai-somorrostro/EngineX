# EngineX

Manual de trabajo del asistente de coches **Antonio Lobato**.

```mermaid
flowchart LR
    PDF["Manuales PDF"] --> C["Fragmentación"]
    CSV["Fichas CSV"] --> C
    C --> MD["Markdown por marca"]
    C --> IMG["Imágenes por marca y modelo"]
    MD --> V["Vectores de texto con MiniLM"]
    MD -. "Página de origen" .-> IMG
```

## Avances del reto

| Fase | Estado | Resultado |
| --- | --- | --- |
| 01 · Revisión inicial | Cerrada | Probamos la extracción en el clúster con una página real del Mazda CX-3. |
| 02 · Formato de los documentos | Cerrada | Acordamos conservar el ID, el título, el texto, la fuente y la URL si se conoce. Cada fragmento de PDF lleva también su página. |
| 03 · Preparación de documentos | Cerrada | Verificamos 18 PDF, 2 CSV y 53.849 enlaces a imágenes. El código está integrado en `develop`. |
| 04 · Modelo de embeddings | Cerrada | Elegimos MiniLM y validamos el filtro en Elasticsearch. |

## Preparación de documentos

Preparamos los manuales PDF y las fichas CSV para que Antonio Lobato pueda
buscar información y citar de dónde sale. Los PDF van en `data/docs/<marca>/`
y los CSV en `data/csv/`. El resultado queda en `data/markdown/`, ordenado
por marca. Cada fragmento conserva la página del manual o la fila del CSV.

Las imágenes incrustadas se guardan en `data/images/<marca>/<modelo>/`.
Por ejemplo, las del Mazda CX-3 quedan en `data/images/mazda/cx-3/`.
Si una imagen se repite en el mismo modelo, se guarda una vez y se enlaza
desde todas las páginas donde aparece.

Los fragmentos de texto tienen un máximo de 800 caracteres por defecto y
comparten hasta 100 caracteres con el siguiente fragmento para conservar
el contexto. Recuperamos el manual del Mazda CX-90 PHEV desde el PDF oficial
cuando el archivo anterior dio errores de lectura.

### Cómo ejecutarlo

Con el entorno Python del proyecto activo, desde la raíz del repositorio:

```sh
python -m rag.run_chunking
python -m rag.run_chunking --file data/docs/mazda/2022_cx-3_manual_en_optimized.pdf
```

Usa `--force` para regenerar un Markdown existente o `--text-only` para
extraer solo el texto. El flujo usa Prefect y puede publicar los fragmentos
en Kafka mediante `KAFKA_BOOTSTRAP_SERVERS` y `KAFKA_TOPIC`. Para dejarlo
escuchando en Prefect, ejecútalo con `--serve`.

## Servicios locales en Docker

El entorno de desarrollo usa Elasticsearch, Kibana y Logstash 9.5.5 en Docker
Compose. Elasticsearch tiene tres nodos; usa volúmenes `elasticsearch9_*`
nuevos, separados de los volúmenes del antiguo clúster 8.17. No reutilices
los volúmenes 8.17 con Elasticsearch 9.5.5.

Arranca todos los servicios desde la raíz del repositorio:

```sh
docker compose up -d
docker compose ps
```

`docker compose up -d` arranca todo el proyecto: los servicios de datos y
Prefect, además de Kafka, los tres nodos Elasticsearch, Kibana y Logstash.
También puedes pedir solo una parte:

```sh
# Solo los tres nodos Elasticsearch
docker compose up -d first-node second-node third-node

# Kibana y Logstash; Compose arranca también sus dependencias:
# los tres nodos Elasticsearch y Kafka
docker compose up -d kibana logstash
```

Los tres nodos Elasticsearch pueden ser master. En un clúster nuevo, la
configuración declara los tres como posibles masters iniciales, así que hace
falta quórum: **al menos dos de los tres nodos** para elegir el primer master.
Si arrancas solo uno, no podrá formar el clúster y Elasticsearch puede quedarse
esperando un master; su API no estará disponible. Una vez formado, dos nodos
mantienen el quórum si el tercero está parado. Para el uso normal, arranca los
tres:

```sh
docker compose up -d first-node second-node third-node
```

Si el clúster ya está funcionando y solo reinicias un nodo, puedes iniciarlo
individualmente; se unirá al clúster existente. En cambio, no intentes arrancar
un único nodo para iniciar desde cero un clúster cuyos otros dos nodos están
parados.

Compose respeta el orden de `depends_on`, pero eso solo indica que un servicio
debe arrancarse después de sus dependencias; no garantiza que ya estén listas
para aceptar conexiones. Comprueba el estado con `docker compose ps` y espera
a que Elasticsearch responda, por ejemplo:

```sh
curl "http://127.0.0.1:9201/_cluster/health?wait_for_status=yellow&timeout=60s"
```

URLs desde el equipo anfitrión:

| Servicio | URL |
| --- | --- |
| Elasticsearch (first-node) | `http://127.0.0.1:9200` |
| Elasticsearch (second-node) | `http://127.0.0.1:9201` |
| Elasticsearch (third-node) | `http://127.0.0.1:9202` |
| Kibana | `http://127.0.0.1:5601` |
| Logstash HTTP input | `http://127.0.0.1:8080` |
| Logstash API | `http://127.0.0.1:9600` |

Para indexar y buscar, los comandos Python usan por defecto
`http://127.0.0.1:9201`. Los procesos dentro de Compose, como Logstash, usan
los nombres de servicio (`first-node`, `kafka`) y sus puertos internos.
Kafka publica `localhost:9092` para clientes del anfitrión y `kafka:29092`
para clientes de Docker.

El antiguo clúster nativo de `stack/` no hace falta para el uso diario. Se
puede dejar instalado como respaldo/laboratorio; conviene dejarlo parado para
no reservar memoria. Sus nodos Elasticsearch usan los puertos 9210–9212, pero
su Kibana comparte el puerto 5601 con el Kibana de Docker. En Linux,
Elasticsearch requiere `vm.max_map_count` de al menos `262144` en el host.
Para detener los servicios al acabar:

```sh
docker compose stop
```

## Modelo de embeddings

Comparamos cinco modelos con las mismas diez preguntas en español e inglés.

| Modelo | Parámetros | Español | Inglés |
| --- | ---: | ---: | ---: |
| MiniLM multilingüe | 117,7 M | 4/10 | 5/10 |
| E5 | 278,0 M | 3/10 | 5/10 |
| BGE-M3 | 567,8 M | 4/10 | 6/10 |
| Qwen3-Embedding-0.6B | 595,8 M | 3/10 | 5/10 |
| Qwen3-Embedding-8B | 7.567,3 M | 6/10 | 7/10 |

Para la primera versión usaremos **MiniLM**, preguntas en inglés y un filtro
por marca, modelo y año en Elasticsearch. Si falta un dato para identificar
el manual, Antonio Lobato lo pedirá y conservará la pregunta original.

En la prueba con el manual conocido, MiniLM recuperó la página esperada
en **9 de 10** preguntas en inglés, frente a **8 de 10** con Qwen3-8B.
Repetimos la prueba en una instancia local de Elasticsearch y obtuvimos
el mismo **9 de 10**. Queda llevar el filtro y la aclaración al chatbot.
Añadiremos la traducción automática más adelante.

Consulta la [comparativa completa](docs/models-comparison.md) para ver los
tiempos, la memoria y cómo repetir la prueba.

## Cómo probarlo en el clúster

Desde la raíz del proyecto, con el entorno Python activo, usa el comando del paso que quieras probar.

| Paso | Comando |
| --- | --- |
| Preparar los manuales PDF y las fichas CSV | `python -m rag.run_chunking --no-kafka` |
| Repetir la comparativa con MiniLM | `python embeddings/compare_models.py --models MiniLM` |
| Cargar los manuales en Elasticsearch | `python -m rag.indexar_manuales` |
| Buscar en los manuales | `python -m rag.retrieval_chat` |

Para la búsqueda, escribe la pregunta en inglés. Después introduce la marca,
el modelo y el año cuando te los pida. Por ejemplo, pregunta
`Where should I position the jack when changing a wheel in the Mazda CX-3?`
y escribe `Mazda`, `CX-3` y `2022` en sus campos. Entre los resultados
debería aparecer la página 444 del PDF.

El código sigue el orden de la práctica de clase. Primero
`recuperar_documentos()` usa MiniLM para representar la pregunta y
Elasticsearch busca por similitud en el manual del coche.
Después `construir_contexto()` muestra el texto, el manual y la página.

El índice de prueba se llama `enginex-manuales`. Cárgalo con
`python -m rag.indexar_manuales` después del chunking o al crear un clúster
Docker nuevo. Si estás en una copia de
trabajo y los Markdown están en otra carpeta, pasa su ruta al cargador
con `--markdown-dir`. Puedes indicar otro servidor
con `--url` y otro índice con `--index`. Si el servidor pide una API key,
ponla en `ELASTIC_API_KEY`.

## Respuestas con el modelo local

La terminal sigue el orden de la práctica de RAG. Busca páginas en
Elasticsearch, prepara el contexto y usa Qwen mediante Ollama para redactar
una respuesta en inglés. Cada fuente indica el manual y la página del PDF.
Si los fragmentos recuperados solo hablan del tema, avisa de que falta
información para responder.

```sh
python -m rag.retrieval_chat --url http://127.0.0.1:9201 --index enginex-manuales
```

El chat usa `qwen3.8:27b` con texto. Para descargarlo en Ollama, ejecuta
`ollama pull qwen3.8:27b`. En la terminal puedes elegir otro con
`--modelo-local`. Usa
`--solo-fragmentos` para ver qué recuperó el buscador antes de generar la
respuesta. En la prueba con el Mazda CX-30 de 2026, el TPMS se explicó
citando la página 219. Para el cambio de frenos, el programa indicó que las
páginas recuperadas no explicaban el procedimiento.

## Prueba de respuestas y fuentes

Consulta los resultados de Mazda y Audi, los tiempos de la demo y las
limitaciones en la [evaluación del asistente](docs/evaluacion-asistente.md).

```sh
python -m rag.evaluar_respuestas
```

La prueba usa el índice compartido `enginex-manuales` y muestra las páginas
recuperadas, las citas y los casos sin respuesta. Así podemos ver si el fallo
está en los manuales disponibles, en la búsqueda o en la respuesta.

| Comprobación | Resultado |
| --- | ---: |
| Recuperó y citó la página esperada en las preguntas con evidencia disponible | 3/3 |
| Reconoció la falta de evidencia tras recuperar fragmentos | 2/2 |
| Consultas de Audi sin fragmentos en el índice compartido | 3/8 casos totales |

Las tres citas fueron de Mazda. La respuesta sobre el volante calefactable
citó la página correcta, pero explicó el modo automático y dejó fuera el
encendido manual. Por eso revisamos también el contenido de cada respuesta.

### Audi y contexto de la primera página

Cargamos ocho manuales de Audi en el índice compartido. Al repetir las ocho
preguntas, todas recuperaron fragmentos, cinco de las seis con respuesta
citaron la página esperada y las dos sin evidencia quedaron sin responder.

| Cambio probado | Página esperada citada | Encendido manual del volante explicado |
| --- | ---: | --- |
| MiniLM | 5/6 | No |
| MiniLM y palabras clave | 5/6 | No |
| MiniLM y más texto de la primera página | 5/6 | Sí |
| Palabras clave y más texto de la primera página | 5/6 | Sí |

La terminal añade por defecto más texto de la primera página para redactar
la respuesta. La búsqueda por palabras clave se puede probar con
`--hibrida`. Para comparar las pruebas, ejecuta `python -m rag.evaluar_respuestas`
y añade `--hibrida`, `--pagina-completa` o las dos opciones.

En las preguntas de definición del control de crucero, el buscador da
prioridad a la expresión «cruise control system» que usa el manual.
Comprobamos que el Audi A3 cita la página 170 para el control normal y la
174 para el adaptativo. Con ese ajuste, las ocho preguntas de evaluación
dieron seis citas esperadas y dos avisos de falta de evidencia.

### Qué coches hay en el índice

```sh
python -m rag.retrieval_chat --url http://127.0.0.1:9201 --listar-coches
python -m rag.retrieval_chat --url http://127.0.0.1:9201 --listar-coches audi
```

El catálogo agrupa los fragmentos por marca, modelo y año. Si añades
`--solo-fragmentos` al comando de búsqueda, verás el manual, la página y
la puntuación con la que se ordenó cada resultado. Esa puntuación sirve
para ordenar los resultados y su escala depende del tipo de búsqueda.

## Cómo elige la herramienta

Si preguntas qué coches o manuales están disponibles, Antonio Lobato
consulta el catálogo. Las preguntas sobre el funcionamiento de un coche
usan la búsqueda en el manual. Elige una herramienta por turno.

```text
Which Audi models are available?          → Catálogo
What does the TPMS monitor in the CX-30?  → Búsqueda en el manual
```

Para ver qué eligió, cuántas páginas recuperó o si hubo un error, añade
`--traza` al comando de la terminal.

## Elección del modelo de respuestas

Probamos los dos modelos con las mismas ocho preguntas y los mismos
fragmentos de Elasticsearch.

| Modelo local | Citas esperadas | Detectó falta de evidencia | Tiempo con el modelo cargado |
| --- | ---: | ---: | ---: |
| `qwen2.5vl:7b` | 6/6 | 2/2 | 10,90 s |
| `qwen2.5:3b` | 5/6 | 1/2 | 11,21 s |

El tiempo cubre la evaluación completa, incluida la búsqueda. Ambos modelos
recuperaron las seis páginas esperadas. El de 3B omitió la cita esperada
del líquido limpiaparabrisas y respondió al cambio de frenos sin que las
páginas incluyeran el procedimiento. En esa primera comparativa elegimos el
modelo de 7B.

```sh
python -m rag.evaluar_respuestas --pagina-completa --modelo-local qwen2.5vl:7b
python -m rag.evaluar_respuestas --pagina-completa --modelo-local qwen2.5:3b
```

## API e historial

Levanta la API desde el clúster. Puedes elegir otro modelo con `OLLAMA_MODEL`:

```sh
python -m uvicorn rag.api:app --host 127.0.0.1 --port 8000
```

| Petición | Qué devuelve |
| --- | --- |
| `POST /preguntas` | Respuesta en inglés, manual y página, o un aviso si falta evidencia. |
| `GET /historial?limite=10` | Las últimas diez consultas, de la más reciente a la más antigua. |
| `GET /docs` | Página para probar la API desde el navegador. |

El cuerpo de `POST /preguntas` lleva la pregunta y los datos del coche:

```json
{"pregunta":"What does the TPMS monitor?", "marca":"Mazda", "modelo":"CX-30", "anio":2026}
```

El historial se guarda en Elasticsearch. Puedes cambiar el servidor con
`ELASTIC_URL`, el índice de manuales con `ELASTIC_INDEX` y el de historial
con `ELASTIC_HISTORY_INDEX`. Si el clúster requiere autenticación, usa
`ELASTIC_API_KEY` con permisos de lectura en los manuales y de lectura y
escritura en el historial.

### Probar una pregunta desde la terminal

Con la API en marcha, abre otra terminal del clúster y ejecuta:

```sh
curl -fsS http://127.0.0.1:8000/preguntas \
  -H 'Content-Type: application/json' \
  -d '{"pregunta":"What does the TPMS monitor in the Mazda CX-30?","marca":"Mazda","modelo":"CX-30","anio":2026}'
```

La respuesta debe tener el estado `respondida` y citar la página 219 del
manual. Para comprobar que se guardó, consulta la última entrada:

```sh
curl -fsS 'http://127.0.0.1:8000/historial?limite=1'
```

El `id` de la pregunta debe coincidir con el de la entrada del historial.

### Pantalla de chat

Con Uvicorn en marcha, abre `http://127.0.0.1:8000/`. Si trabajas por
SSH, reenvía el puerto 8000 en el editor. Rellena el coche y escribe la
pregunta en inglés.

La pantalla vive en `rag/web/index.html`. Al enviar el formulario,
JavaScript manda los cuatro campos a `POST /preguntas` y muestra la
respuesta y la página cuando hay una fuente. La API sigue guardando cada
consulta en el historial.

Si el PDF está disponible en `data/docs`, puedes pulsar la fuente para
abrir el manual en la página citada. Si los PDF están en otra carpeta,
indica su ruta con `MANUALES_DIR` al arrancar la API.
