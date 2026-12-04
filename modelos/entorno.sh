# Carga estas rutas con source modelos/entorno.sh desde Bash.
directorio_modelos="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
export OLLAMA_MODELS="$directorio_modelos/ollama"
export HF_HUB_CACHE="$directorio_modelos/huggingface"
export OLLAMA_HOST="127.0.0.1:11446"
unset directorio_modelos
