import json
import os
from pathlib import Path
from urllib.parse import quote, unquote

from PIL import Image

_ROOT = Path(__file__).resolve().parent.parent


def raiz_manuales() -> Path:
    return Path(os.getenv("MANUALES_DIR", _ROOT / "data" / "docs")).resolve()


def raiz_imagenes() -> Path:
    return (raiz_manuales().parent / "images").resolve()


def archivo_manual(ruta: str | Path) -> Path | None:
    raiz = raiz_manuales()
    ruta = Path(ruta)
    if len(ruta.parts) != 2 or ruta.suffix.lower() != ".pdf":
        return None
    archivo = (raiz / ruta).resolve()
    if archivo.is_relative_to(raiz) and archivo.is_file():
        return archivo
    return None


def enlace_manual(manual: str, pagina: int | None = None) -> str | None:
    ruta = Path(manual).with_suffix(".pdf")
    if archivo_manual(ruta):
        url = f"/manuales/{quote(ruta.as_posix())}"
        return f"{url}#page={pagina}" if pagina is not None else url
    return None


def imagenes_de_pagina(manual: str, pagina: int, markdown: Path, imagenes: Path) -> list[str]:
    markdown = markdown.resolve()
    imagenes = imagenes.resolve()
    archivo = (markdown / manual).resolve()
    if not archivo.is_relative_to(markdown) or archivo.suffix != ".md" or not archivo.is_file():
        return []
    candidatas = {}
    with archivo.open(encoding="utf-8") as contenido:
        for linea in contenido:
            if not linea.startswith("<!-- {") or '"image_path"' not in linea:
                continue
            try:
                datos = json.loads(linea.strip()[5:-4])
                if datos.get("page") != pagina:
                    continue
                imagen = (archivo.parent / unquote(datos["image_path"])).resolve()
                if not imagen.is_relative_to(imagenes) or imagen.suffix.lower() != ".png":
                    continue
                with Image.open(imagen) as foto:
                    if foto.width >= 120 and foto.height >= 80:
                        candidatas[imagen] = foto.width * foto.height
            except (OSError, ValueError, KeyError):
                continue
    return [
        p.relative_to(imagenes).as_posix()
        for p in sorted(candidatas, key=candidatas.get, reverse=True)[:2]
    ]
