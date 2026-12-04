from threading import Lock

import torch
from sentence_transformers import SentenceTransformer

_embedder = None
_lock = Lock()


class LocalEmbedder:
    def __init__(self, model_name: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"):
        device = "cuda" if torch.cuda.is_available() else "cpu"
        self.model = SentenceTransformer(model_name, device=device)

    def embed_texts(self, texts: list[str], batch_size: int = 64) -> list[list[float]]:
        vectors = self.model.encode(
            texts,
            batch_size=batch_size,
            show_progress_bar=True,
            normalize_embeddings=True,
        )
        return vectors.tolist()

    def embed_query(self, query: str) -> list[float]:
        vector = self.model.encode(query, normalize_embeddings=True)
        return vector.tolist()


def obtener_embedder() -> LocalEmbedder:
    global _embedder
    with _lock:
        if _embedder is None:
            _embedder = LocalEmbedder()
    return _embedder
