import argparse
import sys
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rag.chunking import chunk_docling_document, chunk_documents
from rag.loader import create_docling_converter, load_csvs

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CARPETA_PDFS = PROJECT_ROOT / "data" / "docs"
CARPETA_CSVS = PROJECT_ROOT / "data" / "csv"
CARPETA_MARKDOWN = PROJECT_ROOT / "data" / "markdown"


def obtener_subcarpeta(ruta_origen: Path, titulo: str) -> str:
    """Determina la subcarpeta (marca) según la ruta original o el nombre del archivo."""
    for base in (CARPETA_PDFS, CARPETA_CSVS):
        if ruta_origen.is_relative_to(base):
            rel_parent = ruta_origen.relative_to(base).parent
            if str(rel_parent) != ".":
                return str(rel_parent)

    marcas = {
        p.name.lower()
        for carpeta in (CARPETA_PDFS, CARPETA_MARKDOWN)
        if carpeta.exists()
        for p in carpeta.iterdir()
        if p.is_dir()
    } | {"audi", "mazda"}

    nombre = titulo.lower()
    for marca in sorted(marcas):
        if marca in nombre:
            return marca
    return ""


def guardar_markdown(md_path: Path, titulo: str, chunks: list[dict]) -> None:
    """Escribe los chunks de un archivo en su Markdown correspondiente."""
    md_path.parent.mkdir(parents=True, exist_ok=True)
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(f"# {titulo}\n\n")
        for i, chunk in enumerate(chunks):
            f.write(f"## Chunk {i + 1}\n\n")
            f.write(chunk["content"])
            f.write("\n\n---\n\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Chunkea PDFs (Docling) y CSVs a Markdown.")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Regenera los archivos .md aunque ya existan en data/markdown.",
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=800,
        help="Tamaño máximo aproximado por chunk en caracteres (default: 800).",
    )
    args = parser.parse_args()

    CARPETA_MARKDOWN.mkdir(parents=True, exist_ok=True)
    total_chunks = 0

    # 1. Procesar y guardar PDFs uno a uno con Docling (GPU + sin OCR redundante)
    pdf_paths = sorted(CARPETA_PDFS.rglob("*.pdf"))
    pendientes = []
    for pdf_path in pdf_paths:
        subcarpeta = obtener_subcarpeta(pdf_path, pdf_path.stem)
        destino = (CARPETA_MARKDOWN / subcarpeta if subcarpeta else CARPETA_MARKDOWN) / f"{pdf_path.stem}.md"
        if not args.force and destino.exists() and destino.stat().st_size > 0:
            print(f"⏭️  Ya existe, saltando: {destino.relative_to(CARPETA_MARKDOWN)}")
        else:
            pendientes.append((pdf_path, destino))

    if pendientes:
        converter = create_docling_converter(do_ocr=False, do_table_structure=True, batch_size=32)
        for idx, (pdf_path, md_path) in enumerate(pendientes, start=1):
            t0 = time.time()
            print(f"📄 [{idx}/{len(pendientes)}] Procesando con Docling: {pdf_path.name}...")
            try:
                result = converter.convert(str(pdf_path))
                chunks = chunk_docling_document(
                    result.document,
                    title=pdf_path.stem,
                    url=str(pdf_path),
                    chunk_size=args.chunk_size,
                )
                guardar_markdown(md_path, pdf_path.stem, chunks)
                total_chunks += len(chunks)
                ruta_rel = md_path.relative_to(CARPETA_MARKDOWN)
                print(f"✅ Guardado: {ruta_rel} ({len(chunks)} chunks en {time.time() - t0:.1f}s)")
            except Exception as e:
                print(f"⚠️  Error procesando {pdf_path.name}: {e}")

    # 2. Procesar y guardar CSVs por archivo
    docs_csv = load_csvs(str(CARPETA_CSVS))
    chunks_csv = chunk_documents(docs_csv, chunk_size=args.chunk_size, chunk_overlap=100)
    chunks_por_csv: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for chunk in chunks_csv:
        subcarpeta = obtener_subcarpeta(Path(chunk["url"]), chunk["title"])
        chunks_por_csv[(subcarpeta, chunk["title"])].append(chunk)

    for (subcarpeta, titulo), chunks in chunks_por_csv.items():
        destino_dir = CARPETA_MARKDOWN / subcarpeta if subcarpeta else CARPETA_MARKDOWN
        md_path = destino_dir / f"{titulo}.md"
        if not args.force and md_path.exists() and md_path.stat().st_size > 0:
            print(f"⏭️  Ya existe, saltando: {md_path.relative_to(CARPETA_MARKDOWN)}")
            continue
        guardar_markdown(md_path, titulo, chunks)
        total_chunks += len(chunks)
        print(f"✅ Guardado: {md_path.relative_to(CARPETA_MARKDOWN)} ({len(chunks)} chunks)")

    print(f"\n📁 Proceso terminado. Nuevos chunks guardados: {total_chunks} en {CARPETA_MARKDOWN}")


if __name__ == "__main__":
    main()
