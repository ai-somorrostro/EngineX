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
4. **Mejoras propuestas a futuro:**
   - Añadir reranking ligero o búsqueda híbrida por defecto cuando la similitud coseno sea baja.
   - Guardar en el índice de historial también la latencia (`tiempo_respuesta_ms`) y la traza de herramientas del agente para monitorizarlas en Kibana.

---

## 4. Riesgos, privacidad y aspectos legales

| Riesgo | Prioridad | Consecuencia | Medida aplicada / propuesta |
| :--- | :---: | :--- | :--- |
| **Instrucción mecánica o de seguridad vial incorrecta** | Alta | Daños materiales o riesgo físico si el usuario sigue pasos inventados o de otro año/modelo. | Abstención estricta (`SIN_EVIDENCIA`), cita obligatoria de manual y página PDF, filtrado estricto por marca/modelo/año y selección explícita de año (`ElegirAnio`). |
| **Datos personales en el historial o en videollamada (RGPD)** | Alta | Almacenamiento de datos personales escritos en preguntas, audio o frames de cámara. | Las sesiones en `rag/conversaciones.py` usan UUID en `X-Chat-Session` hasheado con SHA-256 (`huella`), no se almacenan grabaciones de vídeo/audio en disco tras la transcripción ASR, y se define retención mediante políticas ILM en Elasticsearch. |
| **Propiedad intelectual y licencias de manuales** | Media | Redistribución no autorizada de PDFs de fabricantes. | Respeto de `robots.txt` y condiciones de uso en el scraper, uso educativo/demostrativo local y control de exposición pública de `data/docs`. |
| **Cobertura incompleta de marcas o años** | Media | El usuario recibe ausencia de manual para vehículos no indexados. | Consulta previa al catálogo (`GET /catalogo`) y respuesta explícita `sin_manual` sin recurrir a conocimiento paramétrico del LLM. |

---

## 5. Seguridad del sistema

| Amenaza | Vector / Impacto | Medida de prevención y mitigación |
| :--- | :--- | :--- |
| **Prompt Injection en consultas o documentos** | Un texto malicioso podría intentar alterar el formato de salida o ignorar las reglas de abstención. | Separación de roles (`system` / `user`), validación estricta de salida mediante `json_schema` (`strict: True`) en `llama-server`, y verificación en código de que los índices citados en `fuentes` pertenecen al rango de documentos recuperados. |
| **Abuso de API / Denegación de servicio (GPU/RAM)** | Peticiones masivas o textos muy largos que saturen `llama-server` o Elasticsearch. | Validación formal en Pydantic (`StringConstraints(max_length=1000)` en preguntas, `max_length=80` en marca/modelo, límites de paginación), bloqueo de concurrencia con `_llama_lock` y descarga automática de GPU por inactividad (`TIMEOUT_INACTIVIDAD_S = 120.0`). |
| **Exposición de servicios internos y secretos** | Acceso sin control a Elasticsearch, Kibana o fuga de tokens (`NGROK_AUTHTOKEN`, `ELASTIC_API_KEY`). | Puertos ligados a `127.0.0.1` en `docker-compose.yml`, secretos fuera de Git (`.env` en `.gitignore`) y soporte de autenticación por `ApiKey` en `rag/infra/elastic.py`. |
| **Path Traversal en descarga de imágenes o manuales** | Petición de archivos arbitrarios del servidor vía rutas de manual/imagen. | Resolución canónica de rutas y comprobación explícita de pertenencia al directorio raíz (`is_relative_to`) antes de servir archivos en `rag/api.py` y `rag/indexar_manuales.py`. |

---

## 6. Sesgos e IA responsable

- **Sesgo de cobertura (catálogo):** El corpus actual tiene mayor profundidad en Mazda (2024–2026) que en otras marcas (p. ej. Audi solo en pruebas específicas). Para evitar respuestas sesgadas o inventadas fuera de cobertura, el sistema verifica el catálogo real antes de responder y devuelve `sin_manual` si falta el vehículo.
- **Sesgo lingüístico e idiomático:** Los manuales indexados están mayoritariamente en inglés (especificaciones de EE. UU., unidades imperiales como *psi* o *miles*), mientras el usuario pregunta en castellano. `consulta_en_ingles` traduce conservando la intención exacta y `responder_con_fuentes` preserva las unidades originales del manual para no introducir errores de conversión.
- **Transparencia y explicabilidad:** Cada respuesta incluye las citas exactas (`manual` y `pagina`), enlaces al PDF e imágenes verificadas de la página, y en el modo agéntico (`POST /chat/agente` o `--agente`) devuelve la traza completa de herramientas usadas sobre Elasticsearch (`busqueda_semantica`, `busqueda_palabras_clave`, `filtro_fecha_fuente`, `agregacion_catalogo`).
