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
