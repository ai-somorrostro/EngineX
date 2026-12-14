# Cómo funciona EngineX por dentro (Guía sencilla)

Esta guía explica **cómo y por qué** funcionan las piezas principales de EngineX sin entrar en código. La idea es entender qué pasa desde que llega un manual en PDF o una ficha de coche hasta que el asistente responde una pregunta, manteniendo las imágenes limpias, todo automatizado y los modelos evaluados para saber cuál rinde mejor.

En pocas palabras, el sistema hace tres grandes cosas:
1. **Prepara y limpia los manuales** (quita texto basura, elimina imágenes decorativas con un modelo visual y convierte todo a archivos Markdown ordenados).
2. **Automatiza el movimiento de datos** con **Prefect** (el director de orquesta) y **Kafka** (la cinta transportadora), combinando tareas que saltan solas al detectar archivos nuevos con otras que puedes lanzar tú cuando quieras.
3. **Pone a prueba sus propios modelos** cruzando datos entre el modelo de chat, los buscadores de texto (embeddings) y los filtros visuales para elegir la combinación más rápida, ligera y fiable.

---

## 1. Limpieza de datos, filtrado de imágenes y paso a Markdown (`.md`)

Cuando descargas un manual oficial en PDF o un CSV con datos de vehículos, el material viene pensado para leerse en pantalla o imprimirse, no para que lo entienda una inteligencia artificial. Si se mete tal cual en un buscador, aparecen palabras partidas, puntos infinitos de los índices y miles de imágenes de relleno (sombras, líneas o fondos de color) que ocupan espacio y confunden al asistente.

![Limpieza de datos, conversión a Markdown y filtrado de imágenes](docs/diagramas/limpieza-datos-imagenes.jpg)

### ¿Qué información quitamos y cómo se limpian los datos?

La limpieza ocurre en varias capas para que cada base de datos reciba solo información útil:

- **Limpieza del texto de los PDF (`rag/loader.py`):**
  Al leer cada página del manual se corrigen los saltos de línea mezclados, se eliminan los guiones suaves invisibles que usan los PDF para partir palabras al final de un renglón y se borran caracteres de control ocultos. También se eliminan las largas ristras de puntos suspensivos típicas de los índices (por ejemplo `Frenos ............ 214`), así como espacios, tabulaciones y saltos de línea repetidos.
- **Segunda limpieza antes de indexar en Elasticsearch (`rag/indexar_manuales.py`):**
  Antes de calcular los vectores de búsqueda se quitan caracteres invisibles de ancho cero y guiones de corte, se descartan los fragmentos demasiado cortos (menos de 20 caracteres, que suelen ser cabeceras sueltas o números de página sin contexto) y se eliminan fragmentos repetidos dentro del mismo manual.
- **Limpieza de los CSV del catálogo (`rag/loader.py` y `Web/importar_datos.py`):**
  Con ayuda de **Polars** (al convertir a fragmentos) y del importador web, se limpian espacios sobrantes en cabeceras y valores, y se transforman etiquetas vacías o de relleno (`NA`, `N/A`, `null`, `None`) en nulos reales. Además, se borran filas totalmente vacías o duplicadas, se limpian los años con revisión de mitad de año (por ejemplo quitando el `.5` para poder filtrar por año entero en la web, conservando el dato original en JSON) y se traducen los tipos de combustible al español (*Gasolina*, *Diésel*, *Eléctrico*, *Híbrido enchufable*).
- **Limpieza en streaming hacia PostgreSQL (`rag/kafka_to_postgres.py`):**
  Cuando los fragmentos pasan por Kafka, **Polars** vuelve a normalizar espacios múltiples en el contenido, extrae el año automáticamente del título del manual cuando empieza por cuatro dígitos, pasa la marca a minúsculas y separa todo ordenadamente en tres tablas: documentos, fragmentos de texto e imágenes, ignorando duplicados si un mismo fragmento llegase dos veces.

### ¿Cómo funciona el modelo de decisión para eliminar imágenes sobrantes?

Un manual de 500 páginas puede contener cientos o miles de imágenes incrustadas. Muchas son útiles (diagramas de seguridad, ubicación del gato, botones, testigos del cuadro), pero muchísimas otras son simples adornos del maquetado del PDF (sombras grises, degradados, bordes de página o pequeños bloques de color). Para no guardar basura ni enseñársela al usuario en el chat, `rag/limpieza_imagenes.py` aplica un embudo en tres pasos:

1. **Sin copias repetidas desde el minuto cero (`rag/loader.py`):**
   Al extraer cada imagen del PDF, se calcula una huella digital única de sus píxeles (un hash SHA-256). Si el mismo icono de advertencia aparece en 60 páginas distintas del mismo coche, se guarda **un único archivo** en disco dentro de `data/images/<marca>/<modelo>/` y todas esas páginas apuntan a él.
2. **Filtro rápido en CPU (reglas obvias):**
   Antes de gastar recursos de la tarjeta gráfica (GPU), Python abre cada imagen y borra directamente las que son basura evidente:
   - Imágenes diminutas (si su lado más corto mide 4 píxeles o menos).
   - Líneas finas y larguísimas (si un lado es 190 veces más largo que el otro o más, típico de separadores de página).
   - Imágenes de un único color sólido (todos sus píxeles son iguales).
3. **El modelo de decisión visual (`d1-2B` en GPU):**
   Las imágenes que superan las reglas básicas pasan a un modelo visual pequeño y rápido llamado **`d1-2B`**. Para ir mucho más deprisa, las imágenes se agrupan en lotes grandes (384 imágenes por tanda por defecto) mientras otro hilo prepara el siguiente lote en paralelo para que la tarjeta gráfica no pierda tiempo esperando.
   A este modelo se le plantea siempre una pregunta cerrada de **«sí» o «no»** con criterios muy concretos:
   - **«Sí» (se guarda):** ilustraciones útiles del coche, piezas, mandos, herramientas, iconos del salpicadero o diagramas técnicos y de seguridad.
   - **«No» (se borra):** sombras, degradados, bordes, separadores o rellenos abstractos sin valor técnico.

Para no repetir trabajo en futuras ejecuciones, el sistema tiene memoria:
- Todas las imágenes que el modelo aprueba se apuntan en `data/images/verificadas.csv`. Si vuelves a pasar el limpiador más adelante, esas ni se miran.
- Si dentro del mismo lote o ejecución aparece otra imagen con el mismo nombre/huella, se reutiliza la decisión ya tomada sin volver a preguntar al modelo.
- Todas las imágenes marcadas como «no» se borran directamente del disco.

Por último, cuando el chat responde una pregunta y busca fotos de la página citada (`rag/imagenes_manual.py`), vuelve a comprobar que el archivo exista en disco (así nunca intenta mostrar una imagen que el limpiador eliminó), exige que mida al menos 120×80 píxeles para que se vea bien y enseña como máximo las **2 imágenes más grandes** de esa página.

### ¿Cómo se pasan los datos a `.md` y cómo se trocean?

Se usa **Markdown (`.md`)** como formato intermedio porque es texto ligero que puede leer cualquier persona de un vistazo y, al mismo tiempo, permite incrustar metadatos estructurados invisibles y enlaces a imágenes en un único archivo.

El proceso (`rag/run_chunking.py` y `rag/chunking.py`) funciona así:

- **Recorrido ordenado:** En los PDF se avanza página a página extrayendo primero su texto limpio y después las referencias a las imágenes únicas de esa página. En los CSV se recorre fila a fila convirtiendo cada registro en líneas de «campo: valor».
- **Troceado inteligente (chunking):** Los textos largos se dividen en bloques de hasta **800 caracteres** con **100 caracteres de solape** entre un bloque y el siguiente.
  - *¿Por qué 800 caracteres?* Porque si un fragmento es demasiado largo, el modelo de búsqueda mezcla muchos temas en un solo vector y pierde precisión; si es demasiado corto, pierde el sentido.
  - *¿Por qué 100 de solape?* Para que si una explicación importante queda justo en el corte, el siguiente fragmento empiece un poco antes y conserve el contexto.
  - *¿Cómo evita cortar mal?* El algoritmo nunca parte palabras por la mitad si puede evitarlo: primero busca terminar en un salto de párrafo, si no hay ninguno cerca busca el final de una oración (`.`, `!`, `?`), y solo como último recurso corta en un salto de línea o un espacio. Lo mismo hace al calcular dónde empieza el solape del siguiente bloque.
- **Estructura del `.md` final:** Cada fragmento queda guardado bajo un título (`## Chunk 1`, `## Chunk 2`...) con un comentario HTML oculto encima que guarda en JSON su identidad (ID único, ruta del manual, fuente, número de página o de fila y, cuando es una imagen, su ID y ruta relativa), seguido del texto limpio o del enlace Markdown a la imagen.

---

## 2. Kafka y Prefect: cómo funcionan y cómo está todo automatizado

En EngineX conviven muchas tareas distintas: vigilar carpetas, trocear PDFs, limpiar imágenes con GPU, guardar registros en PostgreSQL y mantener actualizado el buscador y la web. Para que no sea un caos ni una tarea bloquee a las demás, el sistema se apoya en **Prefect** y **Kafka**.

![Automatización con Watchdog, Prefect y Kafka](docs/diagramas/kafka-prefect-automatizacion.jpg)

### ¿Qué hace cada herramienta y por qué están separadas?

- **Prefect (el director de orquesta):**
  Prefect organiza los flujos de trabajo. Cada proceso importante (hacer chunking, limpiar imágenes, indexar en Elasticsearch, actualizar la web o lanzar el scraper) está envuelto como un flujo de Prefect. Esto aporta cuatro ventajas clave:
  1. Si una tarea falla por un problema momentáneo (por ejemplo, un archivo bloqueado), Prefect puede reintentarla automáticamente.
  2. Permite ejecutar varios archivos en paralelo y controlar límites (por ejemplo, que la limpieza de imágenes en GPU ejecute solo un trabajo a la vez para no saturar la memoria).
  3. Ofrece un panel visual en `http://127.0.0.1:4200` donde ves qué está corriendo, qué falló, sus registros (logs) y puedes lanzar flujos con un clic.
  4. Permite dejar los flujos «escuchando» en segundo plano (lo que Prefect llama *deployments*) para que reaccionen cuando otro proceso los llame.

- **Kafka (la cinta transportadora de mensajes):**
  Kafka sirve para desacoplar quien produce los datos de quien los guarda. Cuando se trocea un manual, en lugar de conectarse directamente a PostgreSQL y esperar a que termine de insertar miles de filas, el troceador simplemente envía cada fragmento como un mensaje JSON al canal (*topic*) **`rag-chunks`** y sigue trabajando.
  - Al otro lado está el consumidor **`rag/kafka_to_postgres.py`**, que escucha constantemente ese canal, recoge lotes de hasta 500 mensajes cada 2 segundos, los limpia con **Polars** y los guarda en el PostgreSQL de Docker (puerto `5432`). Si PostgreSQL estuviera momentáneamente ocupado o reiniciándose, los mensajes esperan seguros en Kafka sin perderse.
  - Además, la infraestructura incluye un segundo canal en Kafka llamado **`enginex.documents`** conectado a **Logstash** (que también escucha por HTTP en el puerto `8080`) para volcar documentos directamente en el índice `enginex-documents` de Elasticsearch.

> **Nota importante sobre las dos bases PostgreSQL:** En el proyecto hay dos bases PostgreSQL independientes que no se mezclan entre sí. La de **Docker (puerto `5432`)** almacena los documentos, fragmentos e imágenes procesados que llegan desde Kafka. La **local de la web (puerto `55432`)** vive en `Web/` y guarda el catálogo de coches que muestra la página web a partir del CSV.

### ¿Cómo están automatizados? (Lo que va solo)

Cuando se lanza el arrancador de automatizaciones (`rag/automatizaciones.py`), se ponen en marcha **7 procesos en segundo plano** cuyos logs se guardan en `/tmp/`:
- **5 flujos de Prefect en modo escucha:** `limpieza_imagenes`, `chunking_manual`, `actualizar_web`, `indexar_manuales` y `scraper_mazda`.
- **1 consumidor continuo de Kafka:** `kafka_to_postgres`, escuchando sin parar el canal `rag-chunks`.
- **1 vigilante de carpetas (`rag/watch_docs.py`):** usa `watchdog` para vigilar en tiempo real los PDFs dentro de `data/docs/` y el archivo `data/csv/mazda-catalogo.csv`.

A partir de ese momento, el sistema reacciona solo ante dos eventos:

1. **Cuando aparece un PDF nuevo en `data/docs/`:**
   - El vigilante `watch_docs` detecta el archivo y espera unos segundos comprobando que su tamaño deje de crecer (así evita leer un PDF que todavía se está copiando o descargando).
   - En cuanto está completo, ordena a Prefect ejecutar **`chunking-manual`** solo para ese PDF.
   - `chunking-manual` extrae el texto y las imágenes, crea el archivo `.md` y publica los fragmentos en **Kafka (`rag-chunks`)**.
   - Aquí se abren dos caminos automáticos a la vez: por un lado, **`kafka_to_postgres`** recoge los mensajes de Kafka, los limpia con Polars y los inserta en PostgreSQL; por otro, al terminar el chunking con éxito (si extrajo imágenes), el propio flujo dispara en Prefect **`limpieza-imagenes`** para que el modelo `d1-2B` elimine las imágenes decorativas sobrantes.
2. **Cuando cambia el catálogo `data/csv/mazda-catalogo.csv`:**
   - El vigilante espera a que termine de guardarse y calcula su huella SHA-256 para asegurarse de que el contenido ha cambiado de verdad y no disparar ejecuciones repetidas.
   - Si es distinto, ordena a Prefect ejecutar **`actualizar-web`**, que sincroniza la base PostgreSQL local de la aplicación Flask con el nuevo catálogo.

### Qué va solo y qué ejecutas tú manualmente

Aunque la cadena de ingesta está automatizada, todos los flujos están preparados para que también puedas ejecutarlos tú a mano (desde terminal o desde la interfaz web de Prefect en el puerto `4200`), bien porque quieras probar algo puntual o porque prefieras no dejar los procesos en segundo plano.

| Acción o flujo | ¿Va solo o lo ejecutas tú? | Cuándo ocurre / para qué se usa |
| :--- | :--- | :--- |
| **Detectar PDFs nuevos y cambios del CSV** | **Va solo** (con `automatizaciones` activo) | Cada vez que guardas o descargas un PDF en `data/docs/` o se modifica `mazda-catalogo.csv`. |
| **Trocear PDF a `.md` y enviar a Kafka** | **Va solo** al llegar un PDF / **Manual** si quieres | Automático por `watch_docs`; manual en `rag.run_chunking` si quieres procesar un archivo concreto, forzar la regeneración de los `.md` o trabajar sin Kafka / sin imágenes. |
| **Limpiar imágenes con `d1-2B`** | **Va solo** tras el chunking / **Manual** si quieres | Se dispara automáticamente al terminar `chunking-manual`; manual en `rag.limpieza_imagenes` si quieres reevaluar con otro tamaño de lote. |
| **Guardar fragmentos en PostgreSQL (Docker)** | **Va solo** | `kafka_to_postgres` corre en bucle continuo mientras haya automatizaciones activas (o si lo lanzas aparte en una terminal). |
| **Sincronizar catálogo web desde el CSV** | **Va solo** al cambiar el CSV / **Manual** si quieres | Automático por `watch_docs`; manual con `rag.actualizar_web` o `Web/importar_datos.py` cuando la web local esté lista. |
| **Descargar manuales y fotos (Scraper Mazda)** | **Manual** (bajo demanda) | Se lanza con `rag.scrapers.scrapermazda` (o desde Prefect) indicando qué años quieres descargar. Al bajar PDFs y actualizar el CSV, alimenta el circuito automático. |
| **Indexar los `.md` en Elasticsearch** | **Manual** (bajo demanda) | Se ejecuta con `rag.indexar_manuales` (o desde el deployment `indexar-manuales` en Prefect). Es el paso que convierte los textos con MiniLM en vectores y los sube al índice `enginex-manuales` para que el chat pueda buscarlos (con opción de vaciar y reconstruir el índice desde cero). |
| **Encender o apagar todas las automatizaciones** | **Manual** | Arrancas el conjunto con `rag.automatizaciones` y detienes los 7 procesos locales (sin parar Docker) añadiendo la opción de parada `--stop`. |

---

## 3. Modelos, benchmarks, cruce de datos y autoevaluación

En EngineX no se eligió ningún modelo a ojo. Para cada tarea crítica se montó una comparativa medible donde se cruzan aciertos, consumo de memoria de tarjeta gráfica (VRAM) y tiempo de respuesta.

Los modelos principales que intervienen en el proyecto son:
- **Búsqueda semántica (Embeddings):** `MiniLM multilingüe` (el elegido para producción), comparado frente a `EmbeddingGemma`, `multilingual-e5-base`, `BGE-M3`, `Qwen3-Embedding-0.6B` y `Qwen3-Embedding-8B`.
- **Chat y generación de preguntas/respuestas:** `Qwen 3.8 (27B)` en formato GGUF sobre `llama-server` (con soporte multimodal), comparado frente a `qwen2.5:3b`, `qwen2.5vl:7b` e `Inkling 2 Mini`.
- **Decisión de imágenes:** `d1-2B` (el elegido), comparado frente a `clef-flash` y `d1-Omni-2B`.
- **Voz en videollamada:** `Qwen3-ASR-1.7B` para pasar audio a texto en local y `S2-Pro` para la síntesis de voz (TTS).

### Cómo funciona la autoevaluación cruzando Chat + Embeddings

La parte más interesante del benchmark (`modelos_embeding/benchmark/`) es cómo el sistema **se evalúa a sí mismo sin que un humano tenga que redactar cientos de preguntas**. Para lograrlo, utiliza al modelo de **Chat** como un «profesor que inventa el examen» y pone a competir a los modelos de **Embedding** para ver quién encuentra mejor la respuesta.

![Cómo se autoevalúan los modelos en EngineX](docs/diagramas/autoevaluacion-modelos.png)

El proceso funciona en tres fases y cruza varios archivos entre sí:

#### Fase 1: El Chat inventa el examen (`generar_preguntas.py` + `cargarchat.py`)
1. El sistema se conecta a Elasticsearch y coge **fragmentos aleatorios** de los manuales ya indexados (descartando trozos muy cortos de menos de 80 caracteres para que haya sustancia suficiente).
2. Como un fragmento aislado puede quedarse cojo, también busca en Elasticsearch el **contexto cercano**: otros fragmentos de la página anterior, la actual y la siguiente del mismo manual.
3. Para que todos los modelos jueguen con exactamente las mismas reglas, recorre todos los archivos `.md` en orden y asigna a cada fragmento de texto un **número de chunk global único** (del `1` al `N`).
4. Arranca el modelo de chat (`Qwen 3.8 · 27B` mediante `llama-server`) y le entrega la marca, el modelo, el año, el contexto cercano y el fragmento objetivo. Le pide que devuelva en JSON **una única pregunta natural en inglés** que haría un conductor sobre ese fragmento (mencionando marca, modelo y año), **sin responderla**.
5. Cada pregunta se guarda en **`datos.csv`** junto a su coche (`marca`, `modelo`, `anio`), el texto original y su **`numero_chunk` real** (que hace de respuesta correcta secreta). Al acabar, apaga `llama-server` para liberar por completo la memoria GPU.

#### Fase 2: Los modelos de Embedding compiten (`evaluar_embeddings.py` + `cargarembeding.py`)
1. Se cargan las preguntas de `datos.csv` y todos los fragmentos de Elasticsearch correspondientes a los coches de esas preguntas.
2. Se evalúa uno por uno cada modelo descargado en `modelos/embeding/` (`minilm`, `embeddinggemma` y `qwen3`), adaptando automáticamente el formato que necesita cada familia (por ejemplo, prefijos de consulta/documento en `embeddinggemma` o instrucciones de consulta en `qwen3`).
3. **El cruce filtrado por coche:** Para imitar cómo funciona el asistente real (donde primero sabemos qué coche tiene el usuario), cada pregunta **no busca a ciegas en toda la base de datos**, sino que se cruza exclusivamente con los fragmentos de **su misma marca, modelo y año**.
4. Cada modelo convierte las preguntas y fragmentos a vectores y selecciona su **Top 3** de fragmentos más parecidos junto con su puntuación de similitud coseno (guardándolos en nuevas columnas dentro de `datos.csv`, con el formato `[numero_chunk | similitud]`).
5. Al mismo tiempo, cronometra cuánto tarda en procesar cada grupo de coche y mide la memoria VRAM reservada en GPU, anotándolo todo en **`tiempos_vram.json`**.

#### Fase 3: Cruce final y tabla de notas (`resultados.py`)
El script `resultados.py` toma `datos.csv` y **cruza dos columnas**: la columna `numero_chunk` (la respuesta correcta que originó la pregunta en la Fase 1) contra las tres columnas `modelo-top1`, `modelo-top2` y `modelo-top3` (lo que respondió cada embedding en la Fase 2). Después une esos aciertos con la telemetría de `tiempos_vram.json` y genera **`resultadosbenchmarks.csv`**.

**¿Qué significa cada métrica de esa tabla?**
- **Recall@3:** ¿En qué porcentaje de preguntas apareció el fragmento exacto en el Top 3? (1,0000 sería el 100%).
- **Precision@3:** Qué proporción de los 3 resultados devueltos era la correcta (como solo hay 1 fragmento correcto por pregunta, el máximo teórico aquí es 1 de 3, es decir, `0,3333`).
- **MRR@3 (Mean Reciprocal Rank):** Premia que el acierto salga lo más arriba posible: vale `1` si acierta en el 1.º puesto, `0,5` si sale en el 2.º, `0,33` si sale en el 3.º y `0` si no aparece.
- **NDCG@3 y MAP@3:** Otras dos formas estándar de medir la calidad del orden del ranking; cuanto más cerca de `1`, mejor colocado estuvo el fragmento ganador.
- **Similarity score:** Media de confianza (similitud coseno) que el modelo dio a su primera opción.
- **VRAM media y Tiempo de ejecución:** Cuánta memoria GPU consumió de media y cuántos segundos tardó en completar las evaluaciones.

**Resultados registrados en `modelos_embeding/benchmark/resultadosbenchmarks.csv`:**

| Métrica | `embeddinggemma` | `minilm` | `qwen3` (8B) |
| :--- | :---: | :---: | :---: |
| **Recall@3** | 0,7000 | 0,4000 | 0,9167 |
| **Precision@3** | 0,2333 | 0,1333 | 0,3056 |
| **MRR@3** | 0,6417 | 0,3250 | 0,7083 |
| **NDCG@3** | 0,6565 | 0,3446 | 0,7609 |
| **MAP@3** | 0,6417 | 0,3250 | 0,7083 |
| **Similarity score** | 0,6764 | 0,7359 | 0,7515 |
| **VRAM media** | 4,00 GB | **0,68 GB** | 19,22 GB |
| **Tiempo de ejecución** | 499,00 s | **47,27 s** | 1.193,31 s |
| **Preguntas evaluadas** | 20/20 | 20/20 | 12/20 |

Esta prueba deja muy claro el equilibrio: `qwen3` (8B) es un francotirador para acertar el fragmento exacto, pero consume casi **20 GB de VRAM** y tarda casi **20 minutos**; mientras que `minilm` apenas gasta **0,68 GB** y termina en **47 segundos**, aunque le cuesta más cuando se le exige acertar un chunk único de 800 caracteres en lugar de cualquier fragmento de la página correcta.

### La prueba complementaria de Embeddings por página (`embeddings/compare_models.py`)

Como en el asistente real al usuario no le importa qué trocito concreto de 800 caracteres se recuperó sino **si el sistema encontró la página correcta del manual**, se hizo además otra comparativa sobre 4 manuales (5.622 fragmentos) con **10 preguntas reales en español y las mismas 10 en inglés**, comprobando si la página esperada entraba en el Top 5:

- **Buscando a ciegas entre todos los manuales:** `Qwen3-Embedding-8B` fue el mejor (6/10 en español y 7/10 en inglés), frente a `MiniLM` (4/10 en español y 5/10 en inglés).
- **Filtrando por el coche del usuario:** cuando el buscador ya sabe marca, modelo y año y la pregunta está traducida al inglés, **`MiniLM` subió a 9/10 aciertos**, superando incluso a `Qwen3-Embedding-8B` (8/10 en inglés), con un coste muchísimo menor (**521 MiB de memoria GPU y 3,95 s** frente a **15.402 MiB y 239,94 s** de Qwen3-8B).

**Conclusión de diseño:** por esa razón EngineX traduce primero la pregunta del usuario al inglés con el modelo de chat, filtra por el coche elegido y busca con **MiniLM**, consiguiendo alta precisión con un consumo mínimo.

---

### Cómo se evalúan el Chat completo y el Modelo de Decisión de Imágenes

Además del buscador, tanto el asistente conversacional como el filtro de imágenes tienen sus propios bancos de pruebas independientes:

![Cómo se evalúan el Chat y el Modelo de Imágenes](docs/diagramas/evaluacion-chat-y-decision.png)

#### 1. Evaluación del Chat: respuestas, citas y honestidad (`rag/evaluar_respuestas.py`)
Para comprobar si «Antonio Lobato» responde bien de principio a fin, se lanzó una batería de **8 preguntas fijas** sobre Mazda y Audi (6 con respuesta conocida en una página concreta del PDF y **2 preguntas trampa sin respuesta en el manual**, como cambiar los frenos o el precio de reventa actual).

Al evaluar se miden tres cosas clave:
- **Recuperación:** si la página correcta aparece entre las páginas recuperadas (con opción de ampliar toda la página para darle contexto completo).
- **Cita exacta:** si el modelo de chat devuelve la respuesta correcta citando exactamente ese número de página en su salida estructurada JSON (`respuesta` + `fuentes`).
- **Control de alucinaciones:** si en las preguntas trampa el modelo es capaz de abstenerse y devolver el aviso de falta de evidencia en lugar de inventarse pasos.

En esta comparativa se probaron distintos modelos locales:
- `qwen2.5:3b` falló una cita (5/6) y una detección de falta de evidencia (1/2).
- `qwen2.5vl:7b` mejoró a 6/6 citas y 2/2 avisos.
- `Inkling 2 Mini` citó muy bien, pero resultó mucho más lento (6,4 s de mediana frente a 0,7 s de Qwen 2.5 VL).
- **`qwen3.8:27b` (el elegido actualmente)** demostró detectar mejor los matices peligrosos: por ejemplo, en una pregunta sobre *cómo cambiar el aceite* cuando el manual solo explicaba *cómo medir el nivel*, modelos anteriores usaban esa página para improvisar una respuesta, mientras que `qwen3.8:27b` avisó correctamente de que faltaba el procedimiento (con una mediana de 1,63 s una vez cargado el modelo).

#### 2. Evaluación del modelo de decisión de imágenes (`modelos_decision/benchmark/`)
Para no elegir a ciegas el modelo que decide qué imágenes se borran, primero se construyó una referencia humana real:
1. **Etiquetado manual (`clasificadorhumano.py`):** abre un visor web sencillo en `http://127.0.0.1:8765` donde una persona va viendo imágenes extraídas al azar y pulsa `S` (útil) o `N` (decorativa). Así se creó `etiquetas.csv` con **323 imágenes etiquetadas**.
2. **Benchmark visual (`benchmark.py`):** pasa esas mismas 323 imágenes por los modelos candidatos (`clef-flash`, `d1-Omni-2B` y `d1-2B`, tanto en formato GGUF como en lotes por GPU desde 32 hasta 1024 imágenes) y cruza sus votos contra la etiqueta humana (`etiquetas.csv`), anotando aciertos, falsos positivos (*el modelo la guardó pero el humano dijo no*), falsos negativos (*el modelo la borró pero el humano dijo sí*), VRAM media/pico y velocidad.

| Modelo probado | Aciertos | Falsos positivos (`modelo si yo no`) | VRAM media | Velocidad |
| :--- | :---: | :---: | :---: | :---: |
| `clef-flash` | **318 / 323** | 0 | 17,75 GB | 0,133 s/img (43,32 s total) |
| `d1-Omni-2B` | 311 / 323 | 0 | 6,05 GB | 0,053 s/img (17,42 s total) |
| `d1-2B` (GGUF) | 317 / 323 | 0 | 5,83 GB | 0,052 s/img (16,94 s total) |
| **`d1-2B` en lotes (`batch 256-1024`)** | **317 / 323** | **0** | **3,58 GB** | **0,022 - 0,024 s/img (7,13 s total)** |

**Por qué ganó `d1-2B`:** acertó prácticamente lo mismo que `clef-flash` (solo 1 imagen de diferencia sobre 323), tuvo **cero falsos positivos** (no dejó pasar basura decorativa), consumió unas **5 veces menos VRAM media** en modo lotes y tardó apenas **7 segundos** en procesar todas las imágenes frente a los 43 segundos de `clef-flash`. Por eso es el motor que limpia automáticamente las imágenes en producción.
