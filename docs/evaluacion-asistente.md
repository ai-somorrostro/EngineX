# Evaluación del asistente, riesgos y seguridad (MIA)

Este documento recoge el sistema actual de evaluación de **Antonio Lobato**, los resultados medidos en el banco de pruebas automatizado, el análisis de errores y el análisis completo de riesgos, privacidad, seguridad, sesgos e IA responsable.

---

## 1. Sistema actual de evaluación automatizada

La evaluación masiva actual sustituye las pruebas manuales iniciales por un pipeline reproducible de tres fases orquestado desde [modelos_chat/benchmark/todo.py](file:///home/g6/EngineX/modelos_chat/benchmark/todo.py):

1. **Generación automática del examen (`modelos_embeding/benchmark/generar_preguntas.py`):**
   Se extraen fragmentos aleatorios de los manuales indexados en Elasticsearch (descartando fragmentos de menos de 80 caracteres) junto con el contexto de las páginas adyacentes, y un LLM genera preguntas naturales en inglés asociadas a su `marca`, `modelo`, `anio` y `numero_chunk` real en `modelos_embeding/benchmark/datos.csv`.
2. **Evaluación de recuperación con embeddings (`modelos_embeding/benchmark/evaluar_embeddings.py`):**
   Cada modelo de embeddings local (`embeddinggemma`, `minilm`, `qwen3`) busca el Top 3 de fragmentos filtrando por coche y mide `Recall@3`, `Precision@3`, `MRR@3`, `NDCG@3`, `MAP@3`, `Similarity score`, VRAM media y tiempo total.
3. **Evaluación cruzada de modelos de chat (`modelos_chat/benchmark/benchmark.py`):**
   Cada modelo GGUF en `modelos/chat/` responde las **1.000 preguntas** de `datos.csv` midiendo TTFT, tokens/s, tiempo por respuesta y VRAM real del proceso `llama-server` mediante `nvidia-smi`. Después, los propios modelos ejecutan una evaluación por pares (`evaluar_ranking`, **1.005 evaluaciones** en total) clasificando cada respuesta en `2` (correcta), `1` (no lo sabe / abstención) o `0` (incorrecta / alucinación) y asignando un ranking de comprensión (`0-3`).

De forma complementaria, [rag/evaluar_respuestas.py](file:///home/g6/EngineX/rag/evaluar_respuestas.py) se mantiene como prueba de regresión rápida sobre **8 preguntas fijas** (Mazda y Audi, incluyendo 2 preguntas trampa sin evidencia) para verificar la cita exacta de página y la abstención.

---

## 2. Resultados medidos

### 2.1 Recuperación (Embeddings sobre 1.000 preguntas)

Resultados registrados en [modelos_embeding/benchmark/resultadosbenchmarks.csv](file:///home/g6/EngineX/modelos_embeding/benchmark/resultadosbenchmarks.csv):

| Métrica | `embeddinggemma` | `minilm` | `qwen3` (8B) |
| :--- | :---: | :---: | :---: |
| **Recall@3** | 0,6140 | 0,4380 | **0,7120** |
| **Precision@3** | 0,2047 | 0,1460 | **0,2373** |
| **MRR@3** | 0,5022 | 0,3365 | **0,5868** |
| **NDCG@3** | 0,5309 | 0,3626 | **0,6191** |
| **MAP@3** | 0,5022 | 0,3365 | **0,5868** |
| **Similarity score** | 0,6750 | 0,7273 | **0,7476** |
| **VRAM media** | 4,78 GB | **0,69 GB** | 23,43 GB |
| **Tiempo (1.000 preg.)** | 1.863,20 s | **173,05 s** | 11.542,38 s |
| **Evaluadas** | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 |

### 2.2 Generación y control de alucinaciones (Chat sobre 1.005 evaluaciones)

Resultados registrados en [modelos_chat/benchmark/resultados.csv](file:///home/g6/EngineX/modelos_chat/benchmark/resultados.csv) y [modelos_chat/benchmark/tiempos_vram.json](file:///home/g6/EngineX/modelos_chat/benchmark/tiempos_vram.json):

| Métrica | `Qwen4-35B-A3B-UD-Q4_K_XL` | `inkling-2-mini` | `qwen3.8-27b` |
| :--- | :---: | :---: | :---: |
| **% correctas (2)** | **93,63% (941/1.005)** | 92,14% (926/1.005) | 87,86% (883/1.005) |
| **% no lo sabe (1)** | 6,37% (64/1.005) | 6,17% (62/1.005) | 8,96% (90/1.005) |
| **% incorrectas / alucinación (0)** | **0,00% (0/1.005)** | 1,69% (17/1.005) | 3,18% (32/1.005) |
| **% sin alucinar (1 o 2)** | **100,00%** | 98,31% | 96,82% |
| **Comprensión media** | **2,86 / 3** | 1,83 / 3 | 1,31 / 3 |
| **Tokens/s medio** | **112,82 tok/s** | 82,82 tok/s | 37,91 tok/s |
| **Primer token (TTFT)** | 0,73 s | 4,41 s | **0,52 s** |
| **Velocidad media** | 2,09 s/resp | 5,62 s/resp | **1,97 s/resp** |
| **VRAM media / pico** | 22,99 / 23,00 GB | **16,04 / 16,05 GB** | 16,97 / 16,97 GB |
| **Respondidas** | 1.000 / 1.000 | 992 / 1.000 | 1.000 / 1.000 |

### 2.3 Clasificación visual de imágenes (`modelos_decision/benchmark/`)

Sobre 323 imágenes etiquetadas manualmente (`etiquetas.csv`), `d1-2B` en lotes por GPU obtuvo **317 / 323 aciertos** con **0 falsos positivos** (ninguna imagen decorativa retenida), **3,58 GB** de VRAM media y **7,13 s** totales (`0,022–0,024 s/img`), frente a `clef-flash` (318/323, 17,75 GB, 43,32 s).

---

## 3. Análisis de causas de error y mejoras aplicadas

1. **Trade-off entre recuperación exacta de chunk y recuperación de página:**
   En el benchmark de chunk exacto (800 caracteres), `minilm` obtiene `Recall@3 = 0,4380` frente a `0,7120` de `qwen3` (8B), pero consume **34× menos VRAM** (0,69 GB frente a 23,43 GB) y es **66× más rápido** (173 s frente a 11.542 s). Al ampliar la primera página recuperada (`ampliar_contexto`) y combinar búsqueda semántica + léxica + herramientas en el agente (`rag/asistente/busqueda.py`), se compensa la granularidad del corte sin penalizar la latencia.
2. **Alucinaciones en procedimientos incompletos:**
   En las pruebas cualitativas y en el benchmark masivo, `qwen3.8-27b` cometió un **3,18%** de respuestas incorrectas (32/1.005) e `inkling-2-mini` un **1,69%** (17/1.005), mientras que `Qwen4-35B-A3B-UD-Q4_K_XL` (modelo principal actual en `MODELO_LOCAL`) alcanzó **0,00% de respuestas incorrectas** y **100% sin alucinar**, prefiriendo abstenerse (6,37%) cuando la evidencia no basta.
3. **Consultas ambiguas o sin contexto de vehículo:**
   Si el usuario pregunta sin indicar año o cambia de coche a mitad de conversación, recuperar de un año distinto produce instrucciones erróneas. El flujo exige filtrar por `make`, `model` y `year` y devuelve `ElegirAnio` cuando hay múltiples años disponibles.
4. **Validación humana y desglose por marca, modelo, año e idioma:**
   - **Muestra ciega estratificada (`scripts/muestra_revision_mia.py`):** genera `revision.csv` alternando estratos de `(marca, modelo, anio)` sin exponer las notas de los jueces automáticos, y `comparar` calcula el acuerdo y la matriz de confusión frente a cada juez LLM (excluyendo la autoevaluación). La recogida de valoraciones humanas independientes queda lista para ejecutarse con revisores externos.
   - **Distribución real del corpus de evaluación (`modelos_chat/benchmark/datos.csv`, 1.000 preguntas):** `mazda` representa el **96,3%** (963 preguntas) frente a `audi` con el **3,7%** (37 preguntas); por años abarca de `2001` (3) a `2027` (18), con mayor concentración en `2026` (128).
   - **Pruebas equivalentes por marca, año e idioma (`scripts/validar_asistente_mia.py`):** valida pares equivalentes en castellano e inglés sobre `Mazda CX-30` (`2026` y `2023`) y `Audi Q7` (`2026`), además de casos `sin_evidencia`, `sin_manual` y `elegir_anio` en [docs/evidencias/mejoras/mia-validacion.jsonl](evidencias/mejoras/mia-validacion.jsonl).

---

## 4. Riesgos, privacidad y aspectos legales

| Riesgo | Probabilidad / Impacto | Consecuencia | Medida aplicada / verificable |
| :--- | :---: | :--- | :--- |
| **Instrucción mecánica o de seguridad vial incorrecta** | Media / Alta | Daños materiales o riesgo físico si el usuario sigue pasos inventados o de otro año/modelo. | Abstención estricta (`SIN_EVIDENCIA`), citas `[F1]` verificadas en código, filtrado estricto por marca/modelo/año y selección explícita de año (`ElegirAnio`). |
| **Lectura global o cruce de conversaciones (RGPD)** | Media / Alta | Exposición de preguntas o historiales a terceros no autorizados. | `GET /historial` desactivado (`404`) si no hay `ENGINEX_HISTORY_ADMIN_TOKEN`; con token exige `Bearer` (`403` si falla). `/conversaciones` aísla por `X-Chat-Session` (SHA-256 `huella`) y permite borrado (`DELETE`). |
| **Conservación excesiva de datos** | Media / Alta | Retención indefinida de conversaciones o trazas con datos personales. | Separación entre `enginex-historial` (política ILM) y conversaciones de usuario; no se guardan grabaciones de vídeo/audio en disco tras ASR. Antes de exposición pública debe definirse plazo documental de retención y canal RGPD de acceso/supresión. |
| **Propiedad intelectual y licencias de manuales** | Alta / Alta | Redistribución no autorizada de PDFs o imágenes de fabricantes. | Revisión de las [condiciones de Mazda USA](https://www.mazdausa.com/site/terms-of-use) (uso personal informativo con restricciones de republicación). Uso restringido a entorno educativo local; cualquier publicación externa requiere permiso explícito por manual e imagen. |
| **Cobertura desigual entre marcas, años o idiomas** | Alta / Media | Peor desempeño en marcas minoritarias (Audi 3,7%) o años antiguos. | Verificación previa en `/catalogo` y estado `sin_manual` sin recurrir a conocimiento paramétrico; traducción técnica `consulta_en_ingles` para alinear preguntas en castellano con manuales en inglés. |

---

## 5. Seguridad del sistema

| Amenaza | Vector / Impacto | Medida de prevención, control y prueba |
| :--- | :--- | :--- |
| **Acceso no autorizado al historial administrativo** | Lectura masiva de consultas mediante `GET /historial`. | Autenticación `Bearer` frente a `ENGINEX_HISTORY_ADMIN_TOKEN` con `hmac.compare_digest` (`404` si no está configurado, `403` si el token falta o es incorrecto). Verificado en `rag/tests/test_mia_pipeline.py` y `scripts/validar_asistente_mia.py`. |
| **Acceso a conversaciones ajenas** | Enumeración o lectura cruzada en `/conversaciones/{id}`. | Aislamiento por cabecera `X-Chat-Session` hasheada (`404` al consultar desde otra sesión) y borrado verificado (`DELETE` → `204`, posterior `GET` → `404`). |
| **Prompt Injection en consultas o documentos** | Intento de alterar el formato de salida o ignorar reglas de abstención. | Separación `system` / `user`, `json_schema` (`strict: True`) en `llama-server` y filtrado en `rag/api.py` de citas `[Fn]` fuera de `numeros_validos`. |
| **Abuso de API / Denegación de servicio (GPU/RAM)** | Peticiones masivas o textos largos que saturen `llama-server` o Elasticsearch. | Límites Pydantic (`max_length=1000` en `pregunta`, `80` en `marca`/`modelo`, `ge=1900, le=2100` en `anio`), `_llama_lock` y descarga por inactividad (`TIMEOUT_INACTIVIDAD_S = 120.0`). |
| **Exposición de servicios internos y credenciales** | Acceso directo a Elasticsearch/Kibana o fuga de secretos (`ENGINEX_HISTORY_ADMIN_TOKEN`, `ELASTIC_API_KEY`, `NGROK_AUTHTOKEN`). | Puertos ligados a `127.0.0.1` en `docker-compose.yml`, secretos fuera de Git (`.env` en `.gitignore`) y autenticación por `ApiKey` + TLS en Elasticsearch. |
| **Path Traversal en descarga de imágenes o manuales** | Lectura de archivos arbitrarios vía `/imagenes/...` o `/manuales/...`. | Resolución canónica y comprobación `is_relative_to` antes de servir archivos en `rag/api.py` (`404` verificado en `test_abrir_imagen_blocks_path_traversal`). |

---

## 6. Sesgos e IA responsable

- **Cuantificación del sesgo de cobertura (catálogo):** En el banco de 1.000 preguntas (`datos.csv`), **Mazda** concentra el **96,3%** (963) frente al **3,7%** de **Audi** (37), y los años recientes (`2024–2027`) concentran el 23,4% frente a años antiguos como `2001` (0,3%). Para evitar respuestas sesgadas o inventadas en vehículos con menor cobertura, el sistema consulta el catálogo real y devuelve `sin_manual` si falta el modelo/año.
- **Evaluación comparativa por marca, año e idioma:** `scripts/validar_asistente_mia.py` ejecuta pares equivalentes en castellano e inglés sobre `Mazda CX-30` (`2026` y `2023`) y `Audi Q7` (`2026`), registrando estado, páginas y puntuaciones de recuperación en [docs/evidencias/mejoras/mia-validacion.jsonl](evidencias/mejoras/mia-validacion.jsonl).
- **Sesgo lingüístico e idiomático:** Los manuales indexados están en inglés (unidades imperiales como *psi* o *miles*), mientras el usuario pregunta en castellano. `consulta_en_ingles` traduce conservando la intención técnica y `responder_con_fuentes` mantiene las unidades originales del manual para evitar errores de conversión.
- **Medidas específicas para escenarios débiles:**
  1. Ampliar la muestra de manuales no-Mazda en el catálogo antes de habilitar esas marcas en producción.
  2. Ejecutar `scripts/muestra_revision_mia.py` sobre subgrupos minoritarios (`audi`, años `< 2010`) para validar con revisores humanos.
  3. Activar búsqueda híbrida (`--hibrida`) cuando la similitud coseno sea baja y conservar siempre la traza (`traza`) + citas `[F1]` para auditoría.
