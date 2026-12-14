# Modelos y runtimes locales

Los pesos y las cachés de Hugging Face no se incluyen en Git por su tamaño. Colócalos en las rutas indicadas y configura las variables de entorno si usas una ubicación distinta.

## Modelos usados por la aplicación

| Componente | Modelo | Ruta o configuración predeterminada |
| --- | --- | --- |
| Respuestas del asistente | Qwen4-35B-A3B-UD-Q4_K_XL (GGUF) y proyector multimodal | `modelos/chat/Qwen4-35B-A3B-UD-Q4_K_XL.gguf` y `modelos/chat/Qwen4-35B-A3B-UD-Q4_K_XL-mmproj.gguf` |
| Búsqueda semántica | `google/embeddinggemma-300m` (768 dimensiones) | Caché en `modelos/embeding/` mediante `HF_HUB_CACHE` |
| Análisis visual de páginas | `d1-2B` | `modelos/decision/d1-2B/` |
| Transcripción para videollamada | `Qwen3-ASR-1.7B` | `modelos/audio-texto/Qwen3-ASR-1.7B/` |
| Síntesis de voz | `S2-Pro` | `modelos/tts/s2-pro/` |
| Modelo visual auxiliar de videollamada | `qwen3.8-27b` (GGUF) y su proyector | `modelos/chat/qwen3.8-27b.gguf` y `modelos/chat/qwen3.8-27b-mmproj.gguf` |

Las rutas activas del asistente se definen en [`rag/infra/config.py`](../rag/infra/config.py). El servidor GGUF se ejecuta con el binario de `modelos/programas/llama.cpp/llama-b13141/`; el servicio de voz usa `modelos/programas/fish-speech/`.

## Configuración de rutas

Desde la raíz del proyecto, configura la caché de embeddings:

```bash
export HF_HUB_CACHE="$PWD/modelos/embeding"
```

Puedes reemplazar las rutas predeterminadas con `LLAMA_MODEL_PATH`, `LLAMA_MMPROJ_PATH` y `LLAMA_VISION_MODEL_PATH`. El script opcional [`entorno.sh`](entorno.sh) selecciona Qwen3.8-27B para `LLAMA_MODEL_PATH`; al cargarlo, esa variable sustituye el modelo de chat predeterminado Qwen4.

## Modelos conservados para comparación

Los benchmarks guardan modelos alternativos para comparar calidad, latencia y consumo: MiniLM-L12-v2 y Qwen3-Embedding-8B para embeddings; `qwen3.8-27b` e Inkling 2 Mini para generación; y Clef Flash y `d1-Omni-2B` para clasificación de imágenes. Consulta los resultados en `modelos_embeding/benchmark/`, `modelos_chat/benchmark/` y `modelos_decision/benchmark/`.
