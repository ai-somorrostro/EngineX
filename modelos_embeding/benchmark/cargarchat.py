import atexit
import json
import os
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from rag.retrieval_chat import MODELO_LOCAL, llamar_llm, parar_llama, precargar_modelo

MODELO = os.getenv("LLAMA_MODEL_PATH", MODELO_LOCAL)

PROMPT = (
    "You are a driver consulting your car's owner's manual. "
    "Given the vehicle (make, model, and year), the nearby context, and the target excerpt, "
    "write ONE natural question in English that explicitly mentions the car's make, model, and year "
    "(if available) and can be answered by the target excerpt. "
    "Do not answer the question. Return only JSON."
)
ESQUEMA = {
    "type": "object",
    "properties": {"pregunta": {"type": "string"}},
    "required": ["pregunta"],
}


def cargar_chat(modelo: str = MODELO) -> str:
    """Arranca llama-server bajo demanda y precarga el modelo de chat."""
    precargar_modelo(modelo)
    atexit.register(descargar_chat, None, modelo)
    return modelo


def descargar_chat(_cliente=None, _modelo: str = MODELO) -> None:
    """Detiene llama-server para liberar VRAM y RAM al terminar."""
    parar_llama()


def generar_pregunta(
    cliente,
    texto: str,
    contexto: str,
    origen: dict,
    modelo: str = MODELO,
) -> str:
    """Genera una pregunta en inglés sobre el fragmento y su vehículo (incluyendo el año)."""
    modelo_activo = cliente if isinstance(cliente, str) and cliente else modelo
    coche = f"{origen.get('make', '')} {origen.get('model', '')} {origen.get('year') or ''}".strip()
    usuario = f"Vehicle: {coche}\n\nNearby context:\n{contexto}\n\nTarget excerpt:\n{texto}"
    contenido = llamar_llm(
        modelo_activo,
        [{"role": "system", "content": PROMPT}, {"role": "user", "content": usuario}],
        formato=ESQUEMA,
        temperature=0.4,
        num_predict=150,
    )
    return json.loads(contenido)["pregunta"].strip()
