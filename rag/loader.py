import hashlib
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

import polars as pl
from PIL import Image
from pypdf import PdfReader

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
    """Normaliza saltos de línea y elimina caracteres de control en texto de PDF."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00ad", "")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def pdf_sections(path: Path, image_dir: Path | None):
    with path.open("rb") as stream:
        for number, page in enumerate(PdfReader(stream).pages, start=1):
            text = clean_pdf_text(page.extract_text() or "")
            if text:
                yield text, {"page": number}
            if image_dir is None:
                continue
            seen = set()
            for embedded in page.images:
                if embedded.image is None:
                    continue
                asset, image_id = save_image(embedded.image, image_dir)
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
    df = df.with_columns(
        pl.when(pl.col(col).str.strip_chars() != "")
        .then(pl.col(col).str.replace_all(r"\s+", " ").str.strip_chars())
        .otherwise(None)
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
