import csv
import hashlib
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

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


def pdf_sections(path: Path, image_dir: Path | None):
    with path.open("rb") as stream:
        for number, page in enumerate(PdfReader(stream).pages, start=1):
            text = (page.extract_text() or "").strip()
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
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream)
        headers = next(reader, [])
        for number, row in enumerate(reader, start=1):
            if not row or not any(value.strip() for value in row):
                continue
            if len(row) != len(headers):
                raise ValueError(f"Registro CSV {number}: se esperaban {len(headers)} columnas")
            text = "\n".join(
                f"{label}: {value.strip()}"
                for label, value in zip(headers, row)
                if value.strip()
            )
            yield text, {"row": number}
