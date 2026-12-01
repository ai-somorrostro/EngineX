import argparse
import json
import os
import re
from hashlib import sha256
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

from embeddings.embedder import LocalEmbedder
from rag.loader import image_folder


def peticion(url, metodo, datos=None):
    formato = "application/x-ndjson" if isinstance(datos, str) else "application/json"
    cabeceras = {"Content-Type": formato}
    if clave := os.getenv("ELASTIC_API_KEY"):
        cabeceras["Authorization"] = f"ApiKey {clave}"
    cuerpo = datos if isinstance(datos, str) else json.dumps(datos) if datos is not None else None
    solicitud = Request(url, cuerpo.encode() if cuerpo else None, cabeceras, method=metodo)
    with urlopen(solicitud, timeout=60) as respuesta:
        return json.load(respuesta)


def leer_fragmentos(archivo, carpeta):
    manual = archivo.relative_to(carpeta)
    modelo = image_folder(manual, Path()).name
    for bloque in archivo.read_text(encoding="utf-8").split("\n\n---\n\n"):
        inicio = re.search(r"^<!-- (\{.*\}) -->\n\n", bloque, re.MULTILINE)
        if not inicio:
            continue
        datos = json.loads(inicio[1])
        texto = " ".join(bloque[inicio.end():].split())
        if not texto or "page" not in datos or "image_id" in datos:
            continue
        pagina = datos["page"]
        yield datos["id"], {
            "make": manual.parts[0], "model": modelo, "year": int(archivo.stem[:4]),
            "manual": manual.as_posix(), "page": pagina,
            "document_page": f"{manual}:{pagina}", "text": texto,
        }


def main():
    parser = argparse.ArgumentParser(description="Indexa los manuales Markdown con MiniLM.")
    parser.add_argument("--markdown-dir", type=Path, default=Path("data/markdown"))
    parser.add_argument("--url", default="http://127.0.0.1:19200")
    parser.add_argument("--index", default="enginex-manuales")
    args = parser.parse_args()
    archivos = sorted(args.markdown_dir.glob("*/*.md"))
    if not archivos:
        parser.error("No encontré manuales Markdown. Ejecuta primero el chunking.")
    indice = f"{args.url.rstrip('/')}/{quote(args.index, safe='')}"
    campos = {campo: {"type": "keyword"} for campo in ("make", "model", "manual", "document_page")}
    campos.update({
        "year": {"type": "integer"}, "page": {"type": "integer"}, "text": {"type": "text"},
        "embedding": {"type": "dense_vector", "dims": 384, "index": False},
    })
    try:
        peticion(indice, "GET")
    except HTTPError as error:
        if error.code != 404:
            raise
        peticion(indice, "PUT", {"mappings": {"properties": campos}})

    embedder = LocalEmbedder()
    for archivo in archivos:
        if not re.match(r"^\d{4}[-_]", archivo.stem):
            continue
        fragmentos = list(leer_fragmentos(archivo, args.markdown_dir))
        for inicio in range(0, len(fragmentos), 200):
            lote = fragmentos[inicio:inicio + 200]
            vectores = embedder.embed_texts([datos["text"] for _, datos in lote])
            lineas = []
            for (identificador, datos), vector in zip(lote, vectores, strict=True):
                clave = sha256(identificador.encode()).hexdigest()
                lineas.extend((json.dumps({"index": {"_id": clave}}),
                               json.dumps({**datos, "embedding": vector})))
            resultado = peticion(f"{indice}/_bulk", "POST", "\n".join(lineas) + "\n")
            if resultado["errors"]:
                raise RuntimeError(next(item["index"]["error"] for item in resultado["items"]
                                        if "error" in item["index"]))
        print(f"{archivo.name}: {len(fragmentos)} fragmentos", flush=True)
    peticion(f"{indice}/_refresh", "POST")


if __name__ == "__main__":
    main()
