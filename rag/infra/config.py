"""Configuración centralizada y rutas de modelos para el asistente EngineX."""

import os
from pathlib import Path

RAIZ_PROYECTO = Path(__file__).resolve().parent.parent.parent
LLAMA_DIR = RAIZ_PROYECTO / "modelos" / "programas" / "llama.cpp" / "llama-b13141"
CUDART_DIR = RAIZ_PROYECTO / "modelos" / "programas" / "llama.cpp" / "cudart-llama-b13141-bin-ubuntu-cuda-12.8-x64"
MODELO_LOCAL = str(RAIZ_PROYECTO / "modelos" / "chat" / "Qwen4-35B-A3B-UD-Q4_K_XL.gguf")
MODELO_VISION = str(RAIZ_PROYECTO / "modelos" / "chat" / "qwen3.8-27b.gguf")
MMPROJ_LOCAL = str(RAIZ_PROYECTO / "modelos" / "chat" / "Qwen4-35B-A3B-UD-Q4_K_XL-mmproj.gguf")
MMPROJ_VISION = str(RAIZ_PROYECTO / "modelos" / "chat" / "qwen3.8-27b-mmproj.gguf")
LLAMA_URL = os.getenv("LLAMA_SERVER_URL", "http://127.0.0.1:11435").rstrip("/")
SIN_EVIDENCIA = "I couldn't find the answer in the retrieved pages of this manual."
