# Modelos de EngineX

| Modelo | Uso | Carpeta |
| --- | --- | --- |
| MiniLM multilingüe L12 v2 | Convierte las preguntas y los fragmentos de los manuales en vectores para la búsqueda del chat. | `huggingface/` |
| Qwen3-Embedding-8B | Alternativa de embeddings conservada para comparar con MiniLM. | `huggingface/` |
| Qwen 3.8 de 27B | Traduce las consultas al inglés y redacta las respuestas en castellano. | `ollama/` |
| Inkling 2 Mini | Modelo de chat para pruebas. | `ollama/` |

`huggingface/` también incluye los modelos de Docling para procesar documentos.
Los modelos de decisión tienen su propia carpeta, `decision/`.

Desde la raíz de EngineX, `source modelos/entorno.sh` configura las rutas de los
modelos del proyecto. Después, `ollama list` muestra los modelos de chat disponibles.
