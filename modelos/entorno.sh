# Carga estas rutas con source modelos/entorno.sh desde Bash.
directorio_modelos="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
export HF_HUB_CACHE="$directorio_modelos/embeding"
export LLAMA_MODEL_PATH="$directorio_modelos/chat/qwen3.8-27b.gguf"
export LLAMA_MMPROJ_PATH="$directorio_modelos/chat/qwen3.8-27b-mmproj.gguf"
unset directorio_modelos
