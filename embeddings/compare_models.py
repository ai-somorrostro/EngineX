import json
import re
import time
from pathlib import Path

import torch
from sentence_transformers import SentenceTransformer

ROOT = Path(__file__).resolve().parent.parent
MARKDOWN = ROOT / "data" / "markdown"
MODELS = {
    "MiniLM": "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
    "E5": "intfloat/multilingual-e5-base",
    "BGE-M3": "BAAI/bge-m3",
}

CX3 = "mazda/2022_cx-3_manual_en_optimized.md"
CX30 = "mazda/2026-mazda-cx-30-owners-manual.md"
A3 = "audi/2026-audi-a3-owners-manual.md"
Q4 = "audi/2026-audi-q4-e-tron-owners-manual.md"

# Pregunta, manual y página del PDF que contiene la respuesta.
QUESTIONS = [
    ("¿Dónde se coloca el gato al cambiar una rueda en el Mazda CX-3?", CX3, 444),
    ("¿Qué impide que los niños abran desde dentro una puerta trasera del Mazda CX-3?", CX3, 99),
    ("¿Qué dice el manual del Mazda CX-3 sobre arrancar con pinzas si la batería está congelada?", CX3, 451),
    ("¿Para qué sirve el control de crucero del Audi A3?", A3, 170),
    ("¿Cómo se cancela una llamada de emergencia pulsada por error en el Audi A3?", A3, 238),
    ("¿Qué precaución hay que tener al rellenar el líquido del limpiaparabrisas del Audi A3 en invierno?", A3, 306),
    ("¿Qué vigila el sistema TPMS del Mazda CX-30?", CX30, 219),
    ("¿Cómo se enciende la calefacción del volante del Mazda CX-30?", CX30, 364),
    ("¿Qué opciones hay para cargar la batería del Audi Q4 e-tron?", Q4, 111),
    ("¿Se pueden activar varios temporizadores de carga a la vez en el Audi Q4 e-tron?", Q4, 120),
]


def load_fragments():
    fragments = []
    for manual in (CX3, CX30, A3, Q4):
        content = (MARKDOWN / manual).read_text(encoding="utf-8")
        for block in content.split("\n\n---\n\n"):
            match = re.search(r"^<!-- (\{.*\}) -->\n\n", block, re.MULTILINE)
            if match is None:
                continue
            metadata = json.loads(match[1])
            text = " ".join(block[match.end():].split())
            if text and "image_id" not in metadata:
                fragments.append((manual, metadata["page"], text))
    return fragments


def compare(name, model_id, fragments, device):
    model = SentenceTransformer(model_id, device=device, local_files_only=True)
    texts = [fragment[2] for fragment in fragments]
    questions = [item[0] for item in QUESTIONS]
    if name == "E5":
        texts = [f"passage: {text}" for text in texts]
        questions = [f"query: {question}" for question in questions]

    if device == "cuda":
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
    start = time.perf_counter()
    documents = model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
    queries = model.encode(questions, normalize_embeddings=True, show_progress_bar=False)
    if device == "cuda":
        torch.cuda.synchronize()
    elapsed = time.perf_counter() - start
    memory = round(torch.cuda.max_memory_allocated() / 2**20) if device == "cuda" else None

    rankings = (queries @ documents.T).argsort(axis=1)[:, ::-1]
    positions = []
    for (_, manual, page), ranking in zip(QUESTIONS, rankings):
        position = next(
            rank for rank, index in enumerate(ranking, start=1)
            if fragments[index][:2] == (manual, page)
        )
        positions.append(position)

    hits = sum(position <= 5 for position in positions)
    mean_reciprocal_rank = sum(1 / position for position in positions) / len(positions)
    print(
        f"{name}: {hits}/{len(positions)} en top 5 | MRR {mean_reciprocal_rank:.3f} "
        f"| {elapsed:.2f} s | {memory if memory is not None else '-'} MiB "
        f"| {documents.shape[1]} dimensiones | puestos: {positions}",
        flush=True,
    )


def main():
    fragments = load_fragments()
    pages = {(manual, page) for manual, page, _ in fragments}
    for _, manual, page in QUESTIONS:
        if (manual, page) not in pages:
            raise ValueError(f"Falta la página {page} de {manual}")
    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"{len(fragments)} fragmentos, {len(QUESTIONS)} preguntas, dispositivo: {device}", flush=True)
    for name, model_id in MODELS.items():
        compare(name, model_id, fragments, device)


if __name__ == "__main__":
    main()
