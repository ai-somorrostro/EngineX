import json
from urllib.parse import unquote

from PIL import Image


def imagenes_de_pagina(manual, pagina, markdown, imagenes):
    markdown = markdown.resolve()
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
    return [p.relative_to(imagenes).as_posix()
            for p in sorted(candidatas, key=candidatas.get, reverse=True)[:2]]
