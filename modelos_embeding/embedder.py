import gc
import os
from pathlib import Path
from threading import Lock

import torch
from sentence_transformers import SentenceTransformer

DEFAULT_MODEL = "google/embeddinggemma-300m"
CACHE_DIR = Path(__file__).resolve().parent.parent / "modelos" / "embeding"

_embedder = None
_lock = Lock()


def _resolver_modelo(model_name: str) -> tuple[str, bool]:
    """Usa el snapshot local en modelos/embeding si existe para evitar descargas."""
    ruta = Path(model_name)
    if ruta.exists():
        return str(ruta), True
    if "/" not in model_name:
        return model_name, False
    org, nombre = model_name.split("/", 1)
    carpeta = CACHE_DIR / f"models--{org}--{nombre}"
    if not carpeta.is_dir():
        return model_name, False
    ref = carpeta / "refs" / "main"
    if ref.is_file():
        snap = carpeta / "snapshots" / ref.read_text(encoding="utf-8").strip()
        if snap.is_dir():
            return str(snap), True
    snaps = sorted((carpeta / "snapshots").iterdir()) if (carpeta / "snapshots").is_dir() else []
    if snaps:
        return str(snaps[0]), True
    return model_name, False


class LocalEmbedder:
    """Genera embeddings locales normalizados para documentos y consultas del chatbot."""

    def __init__(self, model_name: str | None = None):
        nombre = model_name or os.getenv("EMBEDDING_MODEL", DEFAULT_MODEL)
        ruta, local_only = _resolver_modelo(nombre)
        device = "cuda" if torch.cuda.is_available() else "cpu"
        self.model = SentenceTransformer(ruta, device=device, local_files_only=local_only)
        prompts = getattr(self.model, "prompts", None) or {}
        self._doc_prompt = "document" if "document" in prompts else None
        self._query_prompt = "query" if "query" in prompts else None
        self.dimension = self.model.get_embedding_dimension()

    def embed_texts(self, texts: list[str], batch_size: int = 64, show_progress_bar: bool = True) -> list[list[float]]:
        with torch.inference_mode():
            vectors = self.model.encode(
                texts,
                batch_size=batch_size,
                prompt_name=self._doc_prompt,
                show_progress_bar=show_progress_bar,
                normalize_embeddings=True,
            )
        return vectors.tolist()

    def embed_query(self, query: str) -> list[float]:
        with torch.inference_mode():
            vector = self.model.encode(
                query,
                prompt_name=self._query_prompt,
                normalize_embeddings=True,
                show_progress_bar=False,
            )
        return vector.tolist()


def embedder_cargado() -> bool:
    return _embedder is not None


def obtener_embedder() -> LocalEmbedder:
    global _embedder
    with _lock:
        if _embedder is None:
            _embedder = LocalEmbedder()
        return _embedder


def liberar_embedder():
    global _embedder
    with _lock:
        if _embedder is None:
            return
        _embedder = None
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
