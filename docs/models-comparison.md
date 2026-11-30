# Comparativa de modelos de embeddings

Probamos tres modelos con 10 preguntas en español sobre cuatro manuales en
inglés: Mazda CX-3, Mazda CX-30, Audi A3 y Audi Q4 e-tron. Comparamos los
mismos 5.622 fragmentos de texto, sin los metadatos ni los enlaces de imágenes.

Contamos cuántas veces aparece la página esperada entre los cinco primeros
resultados. El MRR también tiene en cuenta si aparece en los primeros puestos.
El tiempo mide la vectorización de los fragmentos y las preguntas en la RTX
A6000. La memoria es el máximo asignado por PyTorch en la GPU.

| Modelo | Aciertos entre los 5 primeros | MRR | Tiempo | Memoria | Dimensiones |
| --- | ---: | ---: | ---: | ---: | ---: |
| MiniLM multilingüe | 4/10 | 0,275 | 3,77 s | 521 MiB | 384 |
| multilingual-e5-base | 3/10 | 0,185 | 25,97 s | 1.645 MiB | 768 |
| BGE-M3 | 4/10 | 0,210 | 93,32 s | 3.180 MiB | 1024 |

## Decisión

Nos quedamos con MiniLM multilingüe. Empató con BGE-M3 en aciertos, colocó
mejor las páginas esperadas de media y necesitó menos tiempo y memoria.
Con 4 de 10 aciertos todavía hay margen para mejorar la recuperación, sobre
todo cuando distintos manuales describen la misma operación.

## Cómo repetir la prueba

Desde la raíz del repositorio, con los cuatro Markdown generados y los modelos
disponibles en la caché local:

```sh
.venv/bin/python embeddings/compare_models.py
```

El script incluye las diez preguntas y sus páginas. Al ejecutarlo muestra el
puesto de la primera coincidencia para cada pregunta y modelo.
