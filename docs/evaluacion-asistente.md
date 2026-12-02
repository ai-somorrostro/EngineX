# Evaluación del asistente

## Primera prueba en el clúster

Probamos MiniLM y Elasticsearch para recuperar páginas, y Qwen 3.8 de
27B para responder. El índice `enginex-manuales` tenía 68.601 fragmentos de
Mazda. Las tres preguntas de Audi del guion quedaron sin evaluar porque el
índice no contenía documentos de esa marca.

| Comprobación | Resultado |
| --- | ---: |
| Recuperación de la página esperada | 3 de 3 casos de Mazda |
| Cita de la página esperada | 3 de 3 casos de Mazda |
| Aviso cuando faltaba evidencia | 2 de 2 casos de Mazda |
| Preguntas de Audi sin fragmentos | 3 de 8 preguntas totales |

Para repetir esta prueba en el clúster, usa `python -m rag.evaluar_respuestas --pagina-completa`.

## Respuestas y tiempos

Hicimos otra prueba con ocho preguntas en inglés y fragmentos de Mazda
recuperados previamente. El tiempo mide la llamada al modelo y la lectura
de su respuesta estructurada. La mediana con el modelo cargado fue de
1,63 s en las siete consultas posteriores a la primera. La primera llamada
tardó 30,10 s e incluyó la carga del modelo.

| Pregunta | Resultado |
| --- | --- |
| Qué supervisa el TPMS | Presión de cada neumático, página 219 |
| Cómo cambiar el aceite | Avisó de que faltaba el procedimiento |
| Cómo cambiar los frenos | Avisó de que faltaba el procedimiento |
| Qué hace el control de crucero | Mantiene la velocidad fijada, página 322 |
| Qué hacer con el testigo de combustible | Repostar, página 473 |
| Cómo cambiar la pila del mando | Pasos y tipo de pila, páginas 532 y 533 |
| Contraseña Wi-Fi del concesionario | Avisó de que faltaba información |
| Dónde colocar el gato | Punto de apoyo del manual, páginas 444 y 445 |

El caso del aceite muestra por qué se revisa el contenido de la cita.
La página 518 explica cómo comprobar el nivel. Qwen 2.5 la usó para
responder sobre el cambio de aceite y Qwen 3.8 indicó que faltaban
instrucciones para responder a esa pregunta.

## Prueba con Audi

Los PDF del A3 y el Q4 e-tron de 2026 estaban en `data/docs/audi`.
Generamos los Markdown de texto con `rag.run_chunking` y los cargamos con
`rag.indexar_manuales` en el índice de pruebas `enginex-evaluacion-audi`.
El índice tiene 2.958 fragmentos. La demo sigue usando `enginex-manuales`.

| Modelo | Pregunta | Página esperada, recuperada y citada |
| --- | --- | ---: |
| Audi A3 | Precaución con el limpiaparabrisas en invierno | 306 |
| Audi A3 | Qué hace el control de crucero | 170 |
| Audi Q4 e-tron | Si pueden activarse varios temporizadores de carga | 120 |

Para repetir la parte de Audi, usa
`python -m rag.evaluar_respuestas --pagina-completa --index enginex-evaluacion-audi`.
Las cinco preguntas de Mazda quedan fuera al ejecutar el guion con ese índice.
Entre las dos ejecuciones, las seis preguntas con página esperada recuperaron
y citaron esa página. Este resultado corresponde a esas preguntas concretas.

## Tiempos desde la pantalla

Medimos desde que pulsamos «Enviar pregunta» hasta que el navegador mostró
el resultado, con un Mazda CX-30 de 2026. Estos tiempos incluyen la búsqueda,
la generación y el historial.

| Consulta | Tiempo aproximado |
| --- | ---: |
| TPMS, primera consulta de la sesión de prueba | 12,6 s |
| Control de crucero | 3,0 s |
| Cambio de frenos, con aviso de falta de evidencia | 3,9 s |

## Riesgos y medidas

| Riesgo | Medida |
| --- | --- |
| Una página relacionada puede llevar a una respuesta incorrecta sobre mantenimiento. | Citar la página y comprobar que contiene el procedimiento. Si falta, mostrar el aviso de falta de evidencia. |
| Un año incorrecto puede llevar a consultar instrucciones de otro modelo. | Filtrar por marca, modelo y año. Si hay varios años y el usuario omite el año, pedir que elija. |
| Una marca ausente del índice hace que el chat no pueda responder sobre ella. | Comprobar la cobertura por marca antes de evaluar y registrar qué vehículos quedan fuera. |
| El historial puede contener datos personales que el usuario escribe en la pregunta. | Limitar el acceso al historial, evitar pedir datos personales y definir cuánto tiempo se guardan las consultas antes de publicar el servicio. |
| Los manuales pueden tener restricciones de distribución. | Revisar los permisos y las condiciones de uso de cada fuente antes de publicar copias de los PDF. |

La prueba cubre dos marcas, unas pocas preguntas en inglés y consultas
por texto. Queda por ampliar la muestra y verificar el servicio con varios
usuarios durante el despliegue.
