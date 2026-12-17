# Mejoras tras la evaluación del grupo G6

## SBD · dependencias y prueba de ejecución

El scraper se ejecuta bajo demanda. El observador `rag/watch_docs.py` detecta PDF
nuevos y el cambio del CSV de catálogo cuando está iniciado. El PDF activa el
procesamiento de manuales. Un cambio en el catálogo activa la sincronización de
la web. El chunking escribe Markdown y, si el envío está habilitado, publica los
fragmentos en Kafka antes de confirmar el archivo Markdown. La indexación de
manuales en Elasticsearch se ejecuta como flujo separado. La copia SQL tiene
su propio consumidor, que debe activarse con `python -m rag.kafka_to_postgres`
y tener Kafka, PostgreSQL y el esquema disponibles. No necesita Elasticsearch.

La prueba verificable utiliza un CSV sintético y un topic, grupo y esquema
nuevos. El flujo de Prefect ejecuta la task real de chunking, confirma una
publicación Kafka, añade un duplicado y un JSON roto, consume el lote, transforma
en Polars y guarda en SQL. Se simula un fallo transitorio de conexión en el
primer intento de la task SQL. Antes de persistir se comprueba que el offset
sigue pendiente. Prefect registra el reintento y el segundo intento guarda el
lote. Su repetición conserva las claves únicas. Al final se comprueba un JOIN
entre documentos y fragmentos y el offset confirmado.

- Ejecutar desde la raíz con el entorno del proyecto:
  `PREFECT_API_URL=http://127.0.0.1:4200/api python -m scripts.validar_ingesta_sbd`
- Evidencia: [ejecución y resultado SQL](evidencias/mejoras/sbd-ingesta-prefect.txt).
  El registro contiene el identificador de ejecución visible en Prefect.
- Esquema: [rag/sql/schema.sql](../rag/sql/schema.sql).
- Ante un fallo de escritura agotados los reintentos, el consumidor falla sin
  confirmar el lote. Al reanudar el mismo grupo, Kafka puede reenviarlo. Las
  claves de SQL evitan duplicar filas. Un JSON inválido deja tema, partición,
  offset, motivo y huella en `ingesta_rechazos`. El contenido no se copia a SQL.
- La deduplicación de fragmentos usa `chunk_id` y la de documentos usa
  `document_id`. SQL conserva la versión ya insertada. El año desconocido
  sigue siendo NULL. El registro de calidad informa de valores incompletos,
  duplicados y relaciones sin padre.

## MIA · comprobación del asistente

`python -m scripts.validar_asistente_mia` ejecuta pares de consultas en
castellano e inglés con el mismo vehículo y pregunta, un segundo año,
una consulta ajena al manual, un vehículo sin manual y una selección ambigua.
También prueba catálogo, acceso al historial administrativo y aislamiento y
borrado de una conversación sintética. [Resultados](evidencias/mejoras/mia-validacion.jsonl).
El resultado registra estado y fuentes para distinguir fallos operativos, falta
de cobertura, abstención y respuestas con cita. Una coincidencia de estado
no mide la exactitud de todas las afirmaciones. Los pares evalúan el idioma
de entrada. La salida de esa ruta es en castellano.

En el chat, «Ver evidencias del manual» distingue las páginas citadas y las
recuperadas. Las referencias [F1], [F2] indican qué fragmento señala el modelo.
La puntuación ordena los candidatos de esa búsqueda. La correspondencia
semántica se comprueba leyendo el fragmento y el PDF. Algunas respuestas
pueden tener fuentes sin marcas dentro del texto. El contexto adicional de
candidatos se devuelve al cliente y se excluye del historial y de la copia
persistente de la conversación.

### Revisión humana del benchmark

`python -m scripts.muestra_revision_mia preparar --modelo Qwen4-35B-A3B-UD-Q4_K_XL --directorio /tmp/revision-mia` genera una muestra que alterna
marca, modelo y año. Cada revisor recibe solo `revision.csv`. Debe puntuar
2 si la respuesta está respaldada y es correcta, 1 si se abstiene y 0 si
es incorrecta. Añade el motivo y marca los casos ambiguos. Dos revisores
pueden evaluar por separado y resolver los desacuerdos después.
`python -m scripts.muestra_revision_mia comparar /tmp/revision-mia/revision.csv /tmp/revision-mia/referencia.csv`
muestra tamaño comparable, acuerdo y matriz de confusión por juez, excluyendo
la autoevaluación. Los CSV con fragmentos se mantienen en el entorno privado.
El acuerdo humano queda pendiente hasta recoger valoraciones independientes.

## Privacidad, seguridad y fuentes

| Riesgo | Probabilidad / impacto | Medida y comprobación |
|---|---|---|
| Lectura global de preguntas | Media / alto | `GET /historial` está desactivado sin configuración. Con token administrativo exige cabecera Bearer. Comprobación HTTP en la prueba MIA. |
| Acceso a un chat ajeno | Media / alto | La API separa por identificador de sesión. La prueba intenta abrir el mismo chat con otra sesión. El identificador funciona como una credencial; no hay cuentas de usuario. |
| Conservación excesiva | Media / alto | El historial analítico y las conversaciones son índices distintos. Revisar la política ILM efectiva y definir un plazo documentado para las conversaciones. El borrado de un chat se probó; no borra automáticamente el historial analítico independiente. |
| Respuesta con respaldo insuficiente | Media / alto | Identificar vehículo, abstenerse cuando falte evidencia y mostrar las citas y fragmentos para comprobación. |
| Cobertura desigual | Alta / medio | Repetir preguntas equivalentes por marca, año e idioma y contar fallos por grupo. La muestra funcional es reducida. |
| Reutilización de manuales e imágenes | Alta / alto | Registrar procedencia y permiso por material antes de difundirlo. La disponibilidad de descarga no acredita derecho de redistribución. Revisar también el permiso del retrato y recursos del avatar. |

Las [condiciones de Mazda USA](https://www.mazdausa.com/site/terms-of-use)
describen el uso personal informativo de materiales seleccionados con
restricciones de republicación. Debe confirmarse el permiso aplicable a
cada manual, imagen y marca. La publicación externa queda pendiente de
esa revisión. El [RGPD](https://eur-lex.europa.eu/eli/reg/2016/679/oj)
establece limitación del plazo de conservación y derechos de acceso y supresión.
Antes de un despliegue abierto hay que asignar responsable y canal para los
derechos, documentar plazos y cómo aplicar la supresión también a registros y
copias, desplegar autenticación de usuarios, limitar permisos por servicio y
verificar TLS y el aislamiento de las interfaces. El Compose local no acredita
esas garantías para un servicio expuesto al público.

Para el token administrativo, usa `ENGINEX_HISTORY_ADMIN_TOKEN` como secreto
fuera de Git. Si se configura, sirve exclusivamente para la consulta global
de historial; el panel normal del asistente no lo necesita.
