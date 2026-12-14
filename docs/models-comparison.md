# Comparativa de modelos de embeddings

Usamos 5.622 fragmentos de texto de cuatro manuales en inglés. Probamos las
mismas 10 preguntas en español y en inglés, con la misma página esperada en
ambas versiones. Un acierto significa que esa página apareció entre los cinco
primeros resultados.

## Búsqueda en los cuatro manuales

| Modelo | Parámetros | Dimensiones | Español | Inglés | Tiempo | Memoria GPU |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| MiniLM multilingüe | 117.653.760 | 384 | 4/10 | 5/10 | 3,95 s | 521 MiB |
| multilingual-e5-base | 278.043.648 | 768 | 3/10 | 5/10 | 26,03 s | 1.645 MiB |
| BGE-M3 | 567.754.752 | 1024 | 4/10 | 6/10 | 93,41 s | 3.180 MiB |
| Qwen3-Embedding-0.6B | 595.776.512 | 1024 | 3/10 | 5/10 | 40,25 s | 1.650 MiB |
| Qwen3-Embedding-8B | 7.567.295.488 | 4096 | 6/10 | 7/10 | 239,94 s | 15.402 MiB |

Contamos los parámetros de los modelos cargados. El tiempo mide la
vectorización de los fragmentos y las 20 consultas en la RTX A6000. Qwen3
se ejecutó en FP16 y usó las instrucciones de búsqueda de su [ficha oficial](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B).

## Búsqueda con el manual indicado

| Modelo | Español | Inglés |
| --- | ---: | ---: |
| MiniLM | 5/10 | 9/10 |
| Qwen3-Embedding-8B | 9/10 | 8/10 |

El filtro usa el manual del coche mencionado y agrupa los resultados por
página. La página esperada solo se usa para puntuar. Qwen3-8B mejoró la
búsqueda global en ambos idiomas. Para consultas en inglés con el manual
identificado, MiniLM sigue siendo la opción más rápida y obtuvo 9/10.
El conjunto tiene diez preguntas por idioma.

## Decisión para EngineX

1. Buscar en inglés con MiniLM.
2. Identificar la marca, el modelo y el año de la consulta. Si esos datos
   no identifican un manual, pedir la aclaración y conservar la pregunta
   original hasta que el usuario responda.
3. Filtrar en Elasticsearch por esos datos y agrupar por documento y página.
   Mostrar el manual y la página junto al resultado.

En una instancia local de Elasticsearch 9.5.5 indexamos los 5.622 fragmentos.
Aplicamos el filtro por marca, modelo y año, y agrupamos por documento y página.
MiniLM reprodujo el **9 de 10** en inglés. La página que quedó fuera de los cinco
primeros resultados fue la del control de crucero del Audi A3.

En el prototipo se probó también una consulta sin coche. Se conservó la
pregunta inicial y, tras recibir los datos del Mazda CX-3 de 2022, se recuperó
la página 444. La conversación sigue pendiente de integrar en el chatbot.

## Cómo repetir la prueba

Desde la raíz del repositorio, con los modelos descargados en la caché local:

```sh
python modelos_embeding/benchmark/compare_models.py --markdown-dir data/markdown
python modelos_embeding/benchmark/compare_models.py --markdown-dir data/markdown --models MiniLM
python modelos_embeding/benchmark/compare_models.py --markdown-dir data/markdown --models Qwen3-8B
```
