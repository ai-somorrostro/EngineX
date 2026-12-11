# Modelos de EngineX

| Modelo / Programa | Uso | Carpeta |
| --- | --- | --- |
| `fish-speech` y `llama.cpp` | Programas y entornos para ejecutar los modelos TTS y GGUF. | `programas/` |
| MiniLM multilingüe L12 v2 | Convierte las preguntas y los fragmentos de los manuales en vectores para la búsqueda del chat. | `embeding/` |
| Qwen3-Embedding-8B | Alternativa de embeddings conservada para comparar con MiniLM. | `embeding/` |
| Qwen 3.8 de 27B | Traduce las consultas al inglés y redacta las respuestas en castellano. | `chat/ollama/` |
| Inkling 2 Mini | Modelo de chat para pruebas. | `chat/ollama/` |
| Clef Flash, d1-2B y d1-Omni-2B | Clasificación y limpieza de imágenes de manuales. | `decision/` |
| S2-Pro | Pesos del modelo de síntesis de voz (TTS). | `tts/s2-pro/` |
| Qwen3-ASR-1.7B | Transcripción local de audio a texto. | `audio-texto/` |

Los registros de ejecución se guardan en `logs/`.

Desde la raíz de EngineX, `source modelos/entorno.sh` configura las rutas de los
modelos del proyecto (`OLLAMA_MODELS` en `chat/ollama/` y `HF_HUB_CACHE` en `embeding/`).
Después, `ollama list` muestra los modelos de chat disponibles.
