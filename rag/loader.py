import csv
from pathlib import Path
from typing import Iterator

import torch
from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption


def create_docling_converter(
    do_ocr: bool = False,
    do_table_structure: bool = True,
    batch_size: int = 32,
) -> DocumentConverter:
    """Inicializa DocumentConverter optimizado para GPU (CUDA si está disponible)."""
    device = AcceleratorDevice.CUDA if torch.cuda.is_available() else AcceleratorDevice.AUTO
    pipeline_options = PdfPipelineOptions(
        do_ocr=do_ocr,
        do_table_structure=do_table_structure,
        layout_batch_size=batch_size,
        table_batch_size=batch_size,
        accelerator_options=AcceleratorOptions(num_threads=8, device=device),
    )
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options)}
    )


def iter_docling_pdfs(
    pdf_folder: str,
    converter: DocumentConverter | None = None,
) -> Iterator[tuple[Path, object]]:
    """Convierte los PDFs uno a uno con Docling y los va entregando sin acumularlos todos."""
    folder = Path(pdf_folder)
    if converter is None:
        converter = create_docling_converter()

    pdf_paths = sorted(folder.rglob("*.pdf"))
    total = len(pdf_paths)
    for idx, pdf_path in enumerate(pdf_paths, start=1):
        print(f"📄 [{idx}/{total}] Procesando con Docling: {pdf_path.name}...")
        try:
            result = converter.convert(str(pdf_path))
            yield pdf_path, result.document
        except Exception as e:
            print(f"⚠️  No se pudo procesar {pdf_path.name}: {e}")
            continue


def load_pdfs(pdf_folder: str) -> list[dict]:
    documents = []
    for pdf_path, doc in iter_docling_pdfs(pdf_folder):
        try:
            page_numbers = sorted(doc.pages.keys()) if getattr(doc, "pages", None) else []
            if not page_numbers:
                raise ValueError("Sin páginas indexadas")

            for page_num in page_numbers:
                text = doc.export_to_markdown(page_no=page_num).strip()
                if not text:
                    continue

                documents.append({
                    "id": f"{pdf_path.stem}_p{page_num}",
                    "source": "manual_pdf",
                    "title": pdf_path.stem,
                    "content": text,
                    "url": str(pdf_path),
                    "published_at": "",
                    "metadata": {
                        "archivo": pdf_path.name,
                        "pagina": page_num,
                    },
                })
        except (TypeError, ValueError):
            text = doc.export_to_markdown().strip()
            if text:
                documents.append({
                    "id": f"{pdf_path.stem}_p1",
                    "source": "manual_pdf",
                    "title": pdf_path.stem,
                    "content": text,
                    "url": str(pdf_path),
                    "published_at": "",
                    "metadata": {
                        "archivo": pdf_path.name,
                        "pagina": 1,
                    },
                })

    return documents


def load_csvs(csv_folder: str) -> list[dict]:
    documents = []
    folder = Path(csv_folder)

    for csv_path in sorted(folder.rglob("*.csv")):
        with open(csv_path, mode="r", encoding="utf-8-sig", errors="replace") as f:
            reader = csv.DictReader(f)
            for row_num, row in enumerate(reader, start=1):
                text = " | ".join(
                    f"{k}: {v}" for k, v in row.items() if v and str(v).strip()
                )
                if not text:
                    continue

                documents.append({
                    "id": f"{csv_path.stem}_row_{row_num}",
                    "source": "csv_datos",
                    "title": csv_path.stem,
                    "content": text,
                    "url": str(csv_path),
                    "published_at": "",
                    "metadata": {
                        "archivo": csv_path.name,
                        "fila": row_num,
                    },
                })
    return documents
