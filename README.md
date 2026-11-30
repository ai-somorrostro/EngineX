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
| 04 · Modelo de embeddings | Cerrada | Elegimos MiniLM tras probar tres modelos con diez preguntas. |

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

Probamos 10 preguntas en español sobre 5.622 fragmentos de cuatro manuales de
Audi y Mazda. Un acierto significa que la página esperada apareció entre los
cinco primeros resultados.

| Modelo | Aciertos | Tiempo en GPU | Memoria en GPU |
| --- | ---: | ---: | ---: |
| **MiniLM multilingüe** | **4/10** | **3,77 s** | **521 MiB** |
| E5 | 3/10 | 25,97 s | 1.645 MiB |
| BGE-M3 | 4/10 | 93,32 s | 3.180 MiB |

Nos quedamos con **MiniLM**. Empató en aciertos con BGE-M3, colocó las páginas
esperadas más arriba de media y usó menos tiempo y memoria. Los 4 aciertos
miden la búsqueda por similitud de texto en esta prueba. La siguiente fase
probará también la búsqueda por palabras clave y los filtros.

Consulta la [comparativa completa](docs/models-comparison.md) para ver cómo
repetir la prueba.
