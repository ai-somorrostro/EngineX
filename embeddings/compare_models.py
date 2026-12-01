import argparse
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
    "Qwen3": "Qwen/Qwen3-Embedding-0.6B",
    "Qwen3-8B": "Qwen/Qwen3-Embedding-8B",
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


ENGLISH_QUESTIONS = [
    "Where should I position the jack when changing a wheel on the Mazda CX-3?",
    "What stops children from opening a Mazda CX-3 rear door from the inside?",
    "What does the Mazda CX-3 manual say about jump-starting a frozen battery?",
    "What does cruise control do in the Audi A3?",
    "How do I cancel an emergency call started by accident in the Audi A3?",
    "What should I watch out for when refilling Audi A3 windshield washer fluid in winter?",
    "What does the tire pressure monitoring system monitor in the Mazda CX-30?",
    "How do I turn on the heated steering wheel in the Mazda CX-30?",
    "What are the different ways to charge the battery in the Audi Q4 e-tron?",
    "Can several Audi Q4 e-tron charging timers be active at the same time?",
]


def load_fragments(markdown_dir):
    fragments = []
    for manual in (CX3, CX30, A3, Q4):
        content = (markdown_dir / manual).read_text(encoding="utf-8")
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
    is_qwen = model_id.startswith("Qwen/")
    options = {"dtype": torch.float16} if is_qwen and device == "cuda" else {}
    model = SentenceTransformer(
        model_id, device=device, local_files_only=True, model_kwargs=options,
    )
    parameters = sum(parameter.numel() for parameter in model.parameters())
    texts = [fragment[2] for fragment in fragments]
    if len(QUESTIONS) != len(ENGLISH_QUESTIONS):
        raise ValueError("Debe haber una versión inglesa por cada pregunta")
    questions = [item[0] for item in QUESTIONS] + ENGLISH_QUESTIONS
    if name == "E5":
        texts = [f"passage: {text}" for text in texts]
        questions = [f"query: {question}" for question in questions]

    if device == "cuda":
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
    start = time.perf_counter()
    batch_size = 16 if name == "Qwen3-8B" else 32
    documents = model.encode(
        texts, batch_size=batch_size, normalize_embeddings=True, show_progress_bar=True,
    )
    queries = model.encode(
        questions, batch_size=batch_size, prompt_name="query" if is_qwen else None,
        normalize_embeddings=True, show_progress_bar=False,
    )
    if device == "cuda":
        torch.cuda.synchronize()
    elapsed = time.perf_counter() - start
    memory = round(torch.cuda.max_memory_allocated() / 2**20) if device == "cuda" else None

    rankings = (queries @ documents.T).argsort(axis=1)[:, ::-1]
    positions = []
    positions_by_manual = []
    for (_, manual, page), ranking in zip(QUESTIONS * 2, rankings, strict=True):
        position = next(
            rank for rank, index in enumerate(ranking, start=1)
            if fragments[index][:2] == (manual, page)
        )
        positions.append(position)
        # Todas las preguntas de esta prueba nombran el modelo. Simulamos
        # un filtro explícito por ese manual, sin usar la página esperada.
        pages = dict.fromkeys(
            fragments[index][1] for index in ranking if fragments[index][0] == manual
        )
        positions_by_manual.append(list(pages).index(page) + 1)

    print(
        f"{name}: {parameters:,} parámetros | {elapsed:.2f} s "
        f"| {memory if memory is not None else '-'} MiB | {documents.shape[1]} dimensiones",
        flush=True,
    )
    size = len(QUESTIONS)
    for label, results in (("fragmentos", positions), ("páginas en su manual", positions_by_manual)):
        for language, ranks in (("ES", results[:size]), ("EN", results[size:])):
            hits = sum(rank <= 5 for rank in ranks)
            mrr = sum(1 / rank for rank in ranks) / len(ranks)
            print(
                f"  {language}, {label}: {hits}/{len(ranks)} en top 5 "
                f"| MRR {mrr:.3f} | puestos: {ranks}",
                flush=True,
            )


def main():
    parser = argparse.ArgumentParser(description="Compara modelos con preguntas en español e inglés.")
    parser.add_argument("--markdown-dir", type=Path, default=MARKDOWN)
    parser.add_argument("--models", nargs="+", choices=MODELS, default=["MiniLM", "E5", "BGE-M3", "Qwen3"])
    args = parser.parse_args()

    fragments = load_fragments(args.markdown_dir)
    pages = {(manual, page) for manual, page, _ in fragments}
    for _, manual, page in QUESTIONS:
        if (manual, page) not in pages:
            raise ValueError(f"Falta la página {page} de {manual}")
    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"{len(fragments)} fragmentos, {len(QUESTIONS)} preguntas por idioma, dispositivo: {device}", flush=True)
    for name in args.models:
        compare(name, MODELS[name], fragments, device)


if __name__ == "__main__":
    main()
