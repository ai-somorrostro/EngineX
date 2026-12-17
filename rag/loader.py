from __future__ import annotations

from functools import lru_cache
import hashlib
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import TYPE_CHECKING

import polars as pl
from PIL import Image

if TYPE_CHECKING:
    from docling.document_converter import DocumentConverter

_CONVERTER_LOCK = Lock()

def image_folder(document: Path, root: Path) -> Path:
    """Obtiene la marca y el modelo de la ruta relativa a docs/."""
    brand = document.parent.parts[0] if document.parent.parts else "sin-marca"
    name = re.sub(r"[^a-z0-9]+", "-", document.stem.lower()).strip("-")
    name = re.sub(r"^\d{4}-", "", name).removeprefix(f"{brand.lower()}-")
    model = re.split(r"-(?:owners-manual|manual)(?:-|$)", name, maxsplit=1)[0]
    return root / brand / (model or document.stem)


def image_filename(image_id: str) -> str:
    return f"imagen-{image_id[:20]}.png"


def save_image(original: Image.Image, folder: Path) -> tuple[Path, str]:
    """Guarda una copia por conjunto de píxeles, incluida la transparencia."""
    image = original.convert("RGBA")
    image_id = hashlib.sha256(
        f"{image.width}x{image.height}:".encode() + image.tobytes()
    ).hexdigest()
    target = folder / image_filename(image_id)
    if target.exists():
        return target, image_id

    folder.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=folder, prefix=".image-", delete=False) as output:
        temporary = Path(output.name)
        try:
            image.save(output, format="PNG")
            output.close()
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
    return target, image_id


def clean_pdf_text(text: str) -> str:
    """Normaliza saltos de línea, elimina puntos suspensivos y caracteres de control en texto de PDF."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00ad", "")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    text = re.sub(r"(?:\s*\.){3,}|…+", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


@lru_cache(maxsize=2)
def _build_converter(with_images: bool) -> DocumentConverter:
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    options = PdfPipelineOptions(
        do_ocr=False,
        generate_picture_images=with_images,
    )
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
    )


def _get_converter(with_images: bool) -> DocumentConverter:
    with _CONVERTER_LOCK:
        return _build_converter(with_images)


def pdf_sections(path: Path, image_dir: Path | None):
    converter = _get_converter(image_dir is not None)
    doc = converter.convert(path).document

    pictures_by_page: dict[int, list] = {}
    if image_dir is not None:
        for pic in doc.pictures:
            for prov in pic.prov:
                pictures_by_page.setdefault(prov.page_no, []).append(pic)

    for number in sorted(doc.pages):
        text = clean_pdf_text(doc.export_to_markdown(page_no=number, image_placeholder=""))
        if text:
            yield text, {"page": number}
        if image_dir is None:
            continue
        seen = set()
        for pic in pictures_by_page.get(number, ()):
            image = pic.get_image(doc)
            if image is None:
                continue
            asset, image_id = save_image(image, image_dir)
            if asset not in seen:
                seen.add(asset)
                yield asset, {"page": number, "image_id": image_id}


def csv_sections(path: Path):
    """Lee y limpia un CSV con Polars (espacios, nulos y filas duplicadas)."""
    df = pl.read_csv(
        path,
        infer_schema_length=0,
        null_values=["", "NA", "N/A", "null", "None"],
        truncate_ragged_lines=False,
    )
    if df.is_empty() or df.width == 0:
        return

    df = df.rename({col: col.strip() for col in df.columns})
    centinelas = {"", "NA", "N/A", "null", "None"}
    df = df.with_columns(
        pl.when(
            pl.col(col).str.strip_chars().is_in(centinelas)
        )
        .then(None)
        .otherwise(pl.col(col).str.replace_all(r"\s+", " ").str.strip_chars())
        .alias(col)
        for col in df.columns
    )
    df = df.filter(~pl.all_horizontal(pl.all().is_null())).unique(maintain_order=True)

    headers = df.columns
    for number, row in enumerate(df.iter_rows(), start=1):
        text = "\n".join(
            f"{label}: {value}"
            for label, value in zip(headers, row)
            if value is not None
        )
        if text:
            yield text, {"row": number}
