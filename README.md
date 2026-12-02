# EngineX · Antonio Lobato

Antonio Lobato es un asistente para consultar manuales de coches. Escribes una
pregunta en castellano, indicas el vehículo y el chat responde con una cita al
manual. Si el PDF está disponible, el enlace abre la página citada.

## Cómo funciona

```mermaid
flowchart TD
    A["Pregunta en castellano"] --> B{"¿Es una consulta de catálogo?"}
    B -->|Sí| C["Lista de modelos"]
    B -->|No| D["Pide marca, modelo y año si faltan"]
    D --> E["Qwen traduce la consulta al inglés"]
    E --> F["MiniLM y Elasticsearch buscan en el manual del coche"]
    F --> G["Qwen responde en castellano con citas e imágenes disponibles"]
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
- **Interfaz.** Escribe primero tu pregunta. Para consultar un manual, el
  chat pide marca, modelo y año y recuerda el coche durante la conversación.
  Si escribes otro coche, el chat vuelve a responder la última pregunta del
  manual para ese vehículo. Con «sin año» puedes ver los años disponibles.
- **Conversaciones.** La lista lateral permite crear, reabrir y borrar chats.
  Se guardan en Elasticsearch y se asocian al navegador que los creó.
- **Respuestas visuales.** Los procedimientos aparecen como pasos numerados.
  Si hay imágenes extraídas de una página citada, el chat muestra una
  selección de esa página.
- **Catálogo.** Puedes pedir «Lista los modelos de Audi» sin rellenar el
  vehículo. «Lístame los 10 coches con más potencia de Mazda» ordena los
  modelos con cifras de potencia en el CSV. Audi tiene manuales disponibles,
  pero el catálogo todavía carece de datos de potencia para esa marca.


## Probar la demo

Reenvía el puerto **8000** en VS Code por SSH y abre
[Antonio Lobato](http://127.0.0.1:8000/).

- Escribe **«Lístame los modelos de Audi»** para ver el catálogo directamente.
- Pregunta **«¿Qué supervisa el TPMS?»**. Cuando el chat te pida el coche,
  responde **«Mazda CX-30 de 2026»**. Verás la respuesta en castellano, la cita y
  una imagen de la página **219**. Puedes seguir con **«¿Y cuándo me avisa?»**.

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

Qwen 3.8 se ejecuta con Ollama y recibe el texto del manual. Los pesos del
chat y de la búsqueda se guardan en `/home/g6/EngineX/modelos`.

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
