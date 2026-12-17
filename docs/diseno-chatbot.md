# Diseño del Sistema ChatBot · Antonio Lobato (MIA)

Este documento describe el diseño funcional y técnico del asistente conversacional **Antonio Lobato**, respondiendo explícitamente a las decisiones de arquitectura, recuperación, construcción de contexto, generación y explicabilidad.

---

## 1. Análisis del sistema

### ¿Qué información necesita el chatbot?
Para responder de forma precisa y segura sobre mantenimiento, testigos del salpicadero, especificaciones y procedimientos de un vehículo, el chatbot necesita:
1. **Contexto del vehículo del usuario:** `marca`, `modelo` y `anio` (o la lista de años disponibles para resolver ambigüedades mediante `ElegirAnio`).
2. **Pregunta del usuario** (y, en conversaciones de varios turnos, el turno anterior `anterior` para resolver referencias anafóricas).
3. **Catálogo real disponible** (`GET /catalogo` / `manuales_del_modelo`), para verificar si existe documentación indexada antes de intentar responder.
4. **Fragmentos técnicos de los manuales del fabricante** (en `enginex-manuales` de Elasticsearch) e **imágenes verificadas** asociadas a cada página (`data/images/`).

### ¿Qué información debería recuperar?
- **Fragmentos textuales relevantes** del manual exacto del coche seleccionado (filtrando estrictamente por `make`, `model` y `year`), ordenados por relevancia semántica/léxica junto con su **puntuación de recuperación** (`puntuacion`).
- **Contexto adyacente de página** (`ampliar_contexto` en `rag/asistente/busqueda.py`): si un procedimiento abarca más de un fragmento de 800 caracteres, recupera el resto de la página para evitar instrucciones cortadas.
- **Imágenes técnicas de la página** (`rag/imagenes_manual.py`): hasta 2 imágenes relevantes por página (descartadas las decorativas por `d1-2B`, mínimo 120×80 px) para apoyo visual multimodal.

### ¿Qué información debería proporcionar el LLM?
El LLM (`Qwen4-35B-A3B-UD-Q4_K_XL` vía `llama-server`) **no** debe aportar conocimiento paramétrico de memoria sobre el coche, sino:
1. **Traducción/reformulación de consulta (`consulta_en_ingles`):** convierte la pregunta en castellano a una consulta técnica en inglés para alinear el idioma con los manuales indexados.
2. **Planificación agéntica (`ejecutar_agente_busqueda`):** decide qué herramienta de Elasticsearch usar (`busqueda_semantica`, `busqueda_palabras_clave`, `filtro_fecha_fuente`, `agregacion_catalogo` o `finalizar`).
3. **Síntesis fundamentada (`responder_con_fuentes`):** redacta una respuesta clara y directa en castellano (o inglés) **exclusivamente** con los hechos presentes en los fragmentos recuperados, conservando cifras, unidades y advertencias del manual, insertando etiquetas `[[IMG_n]]` cuando corresponda, y devolviendo los índices exactos de los fragmentos empleados (o abstención `SIN_EVIDENCIA` si no hay respaldo suficiente).

---

## 2. Flujo de recuperación, contexto y generación

1. **Verificación de vehículo y catálogo (`rag/api.py` → `resolver_pregunta`):**
   - Normaliza `marca` y `modelo` y consulta `manuales_del_modelo` en Elasticsearch.
   - Si no se indicó `anio` y hay varios manuales disponibles, devuelve `ElegirAnio` para evitar mezclar procedimientos de generaciones distintas.
   - Si no existe manual para ese vehículo, devuelve estado `sin_manual` sin invocar al LLM generador.
2. **Recuperación de documentos (`rag/asistente/busqueda.py` y `rag/asistente/agente.py`):**
   - **Modo estándar (`recuperar_documentos`):** vectoriza la consulta en inglés con **MiniLM multilingüe** (384 dimensiones) y ejecuta una consulta `script_score` (`cosineSimilarity + 1.0`) con filtro booleano estricto (`make`, `model`, `year`) y `collapse` por `document_page`. En modo híbrido (`--hibrida`), combina la búsqueda vectorial con `match` léxico mediante **Reciprocal Rank Fusion (RRF)**.
   - **Modo agéntico (`POST /chat/agente`):** bucle con límite de pasos (`max_pasos = 4`) donde el LLM elige herramientas sobre Elasticsearch y registra cada paso en `traza`.
   - **Ampliación de contexto (`ampliar_contexto`):** completa los fragmentos de la página recuperada para entregar un bloque coherente.
3. **Construcción del contexto (`rag/asistente/llm.py` → `construir_contexto`):**
   - Formatea cada página recuperada con identificador secuencial (`[1]`, `[2]`...), nombre del manual, número de página PDF y texto limpio.
   - Adjunta hasta 4 imágenes codificadas en Base64 (`_preparar_imagenes`) con sus etiquetas `IMG_1..IMG_4` y número de página.
4. **Generación controlada (`responder_con_fuentes`):**
   - Envía el mensaje `system` + `user` a `llama-server` con esquema JSON estricto (`json_schema`, `strict: True`) exigiendo `respuesta` y `fuentes` (lista de enteros).
   - Valida en código que todos los índices en `fuentes` existan en `1..len(documentos)`. Si `respuesta` o `fuentes` están vacíos o fuera de rango, fuerza abstención (`sin_evidencia`).

---

## 3. Explicabilidad del sistema

Cada respuesta de la API (`Respuesta` en `rag/api.py`) expone de forma estructurada:
- **Estado de la respuesta (`estado`):** `respondida`, `sin_evidencia` o `sin_manual`.
- **Citas inline `[F1]`, `[F2]` y verificación:** `responder_con_fuentes` exige al LLM etiquetar cada afirmación con `[F<n>]` apuntando al fragmento recuperado correspondiente. `rag/api.py` filtra mediante `numeros_validos` cualquier etiqueta fuera de rango para impedir citas inventadas.
- **Fuentes citadas (`fuentes`) vs. candidatos recuperados (`recuperados`):** ambos exponen `numero`, `citada` (`True`/`False`), `manual`, `pagina`, `url` (`/manuales/...#page=N`), `fragmento` (texto exacto del manual), `puntuacion` (`_score` de Elasticsearch / RRF) e `imagenes`. Así el usuario y el evaluador pueden comprobar tanto por qué se recuperaron los 5 candidatos como qué fragmento respalda cada frase.
  - *Ejemplo real (`Mazda CX-30 2026`, TPMS):* la respuesta cita `[F1]` («El TPMS monitorea la presión de aire de cada neumático... [F1]») respaldada por la página `219` con `puntuacion: 1.6760417` sobre `5` candidatos recuperados.
- **Traza del agente (`traza`):** lista cronológica de pasos en `POST /chat/agente` indicando herramienta elegida, motivo, parámetros, resultados obtenidos y latencia por paso.
- **Latencia total (`tiempo_respuesta_ms`):** tiempo completo de resolución registrado también en `enginex-historial` para su análisis en Kibana.

---

## 4. Pruebas integradas y robustez

- **Validación HTTP integrada (`scripts/validar_asistente_mia.py`):** prueba el asistente en vivo con pares `es`/`en` para Mazda (`CX-30 2026`, `CX-30 2023`) y Audi (`Q7 2026`), una consulta sin evidencia (`sin_evidencia`), un vehículo sin manual (`sin_manual`), selección ambigua de año (`elegir_anio`), `/catalogo`, protección de `/historial` y aislamiento/borrado de `/conversaciones`. Resultados en [docs/evidencias/mejoras/mia-validacion.jsonl](evidencias/mejoras/mia-validacion.jsonl).
- **Pruebas unitarias (`rag/tests/test_mia_pipeline.py`):** verifican `ElegirAnio`, `sin_manual`, filtrado de citas `[F9]` inválidas, preservación de `recuperados`, límites Pydantic, bloqueo de *path traversal* y autenticación Bearer en `GET /historial` (`6/6` OK).

Para el detalle de métricas de evaluación, análisis de errores, riesgos, privacidad, seguridad y sesgos, consultar [evaluacion-asistente.md](evaluacion-asistente.md).
