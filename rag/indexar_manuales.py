import argparse
import json
import logging
import os
import re
from functools import partial
from hashlib import sha256
from pathlib import Path
from threading import Lock
from urllib.error import HTTPError
from urllib.parse import quote, unquote

from prefect import flow, get_run_logger, task
from prefect.cache_policies import NO_CACHE
from prefect.futures import as_completed
from prefect.task_runners import ThreadPoolTaskRunner

from modelos_embeding.embedder import liberar_embedder, obtener_embedder
from rag.elastic import peticion as peticion_elasticsearch, url_elasticsearch
from rag.loader import image_folder

peticion = partial(peticion_elasticsearch, variable_api_key="INDEXADOR_API_KEY")

DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DEFAULT_MARKDOWN_DIR = DEFAULT_DATA_DIR / "markdown"
DEFAULT_IMAGES_DIR = DEFAULT_DATA_DIR / "images"
_RE_INVISIBLES = re.compile(r"[\u00ad\u200b\x00-\x1f\x7f]")
_RE_GUION_CORTE = re.compile(r"\u2010\s+")
_RE_ESPACIOS = re.compile(r"\s+")
_RE_ANIO = re.compile(r"^(\d{4})(?:[-_]|$)")


def _resolver_imagen(archivo: Path, image_path: str, images_dir: Path | None) -> str | None:
    if images_dir is None or not image_path:
        return None
    imagen = (archivo.parent / unquote(image_path)).resolve()
    if imagen.is_relative_to(images_dir) and imagen.is_file():
        return imagen.relative_to(images_dir).as_posix()
    return None


def leer_fragmentos(archivo: Path, carpeta: Path, images_dir: Path | None = DEFAULT_IMAGES_DIR):
    """Lee los fragmentos de texto de un Markdown y asocia sus imágenes existentes."""
    manual = archivo.relative_to(carpeta)
    marca = manual.parts[0] if len(manual.parts) > 1 else "sin-marca"
    modelo = image_folder(manual, Path()).name
    anio_match = _RE_ANIO.match(archivo.stem)
    anio = int(anio_match[1]) if anio_match else None
    images_root = images_dir.resolve() if images_dir is not None else None

    fragmentos: list[tuple[str, dict]] = []
    imagenes_por_pagina: dict[int, list[str]] = {}
    for bloque in archivo.read_text(encoding="utf-8").split("\n\n---\n\n"):
        inicio = re.search(r"^<!-- (\{.*\}) -->\n\n", bloque, re.MULTILINE)
        if not inicio:
            continue
        datos = json.loads(inicio[1])
        if "page" not in datos:
            continue
        pagina = datos["page"]
        if "image_id" in datos:
            ruta_imagen = _resolver_imagen(archivo, datos.get("image_path", ""), images_root)
            if ruta_imagen:
                lista = imagenes_por_pagina.setdefault(pagina, [])
                if ruta_imagen not in lista:
                    lista.append(ruta_imagen)
            continue
        texto = " ".join(bloque[inicio.end():].split())
        if not texto:
            continue
        fragmentos.append((datos["id"], {
            "make": marca,
            "model": modelo,
            "year": anio,
            "manual": manual.as_posix(),
            "page": pagina,
            "document_page": f"{manual.as_posix()}:{pagina}",
            "text": texto,
        }))

    for identificador, datos in fragmentos:
        yield identificador, {**datos, "images": imagenes_por_pagina.get(datos["page"], [])}


def limpiar_fragmentos(fragmentos: list[tuple[str, dict]], min_chars: int = 20) -> list[tuple[str, dict]]:
    """Limpia, filtra ruido y deduplica fragmentos por (manual, texto) antes de indexar."""
    limpios: list[tuple[str, dict]] = []
    vistos: set[tuple[str, str]] = set()
    for identificador, datos in fragmentos:
        texto = _RE_INVISIBLES.sub("", datos["text"])
        texto = _RE_GUION_CORTE.sub("", texto)
        texto = _RE_ESPACIOS.sub(" ", texto).strip()
        if len(texto) < min_chars:
            continue
        clave = (datos["manual"], texto)
        if clave in vistos:
            continue
        vistos.add(clave)
        limpios.append((identificador, {**datos, "text": texto}))
    return limpios


def _campos_indice(dims: int = 768) -> dict:
    campos = {campo: {"type": "keyword"} for campo in ("make", "model", "manual", "document_page", "images")}
    campos.update({
        "year": {"type": "integer"},
        "page": {"type": "integer"},
        "text": {"type": "text"},
        "embedding": {"type": "dense_vector", "dims": dims, "index": False},
    })
    return campos


def _asegurar_indice(indice: str, force: bool, dims: int = 768) -> None:
    """Prepara el índice de Elasticsearch; con force=True lo elimina y recrea vacío."""
    campos = _campos_indice(dims=dims)
    nombre = unquote(indice.rsplit("/", 1)[-1])
    usa_plantilla = nombre == "enginex-manuales" or nombre.startswith("enginex-manuales-")
    if usa_plantilla:
        # Exigir los analizadores hace fallar la creación si no se ha cargado la plantilla.
        campos["text"].update(analyzer="enginex_ingles", search_analyzer="enginex_ingles_busqueda")

    if force:
        if usa_plantilla:
            base = indice.rsplit("/", 1)[0]
            resultado = peticion(f"{base}/_index_template/_simulate_index/{quote(nombre, safe='')}", "POST")
            texto = resultado["template"]["mappings"]["properties"]["text"]
            if any(texto.get(campo) != campos["text"][campo] for campo in ("analyzer", "search_analyzer")):
                raise RuntimeError(f"No se puede recrear {nombre}: la plantilla no tiene los analizadores de EngineX.")
        try:
            peticion(indice, "DELETE")
        except HTTPError as error:
            if error.code != 404:
                raise
        peticion(indice, "PUT", {"mappings": {"properties": campos}})
        return

    try:
        info = peticion(indice, "GET")
    except HTTPError as error:
        if error.code != 404:
            raise
        try:
            peticion(indice, "PUT", {"mappings": {"properties": campos}})
            return
        except HTTPError as creacion:
            # Otro indexador puede haberlo creado entre ambas peticiones.
            if creacion.code != 400 or b"resource_already_exists_exception" not in creacion.read():
                raise
        info = peticion(indice, "GET")

    for nombre_indexado, metadata in info.items():
        propiedades = metadata.get("mappings", {}).get("properties", {})
        dims_actual = propiedades.get("embedding", {}).get("dims")
        if dims_actual is not None and dims_actual != dims:
            raise RuntimeError(
                f"El índice {nombre_indexado} tiene embeddings de {dims_actual} dimensiones "
                f"y el modelo actual usa {dims}."
            )
        if usa_plantilla:
            texto = propiedades.get("text", {})
            if any(texto.get(campo) != campos["text"][campo] for campo in ("analyzer", "search_analyzer")):
                logging.getLogger(__name__).warning(
                    "El índice %s requiere la migración de manuales descrita en docs/plataforma/mappings.md.",
                    nombre_indexado,
                )
        if "images" not in propiedades:
            peticion(f"{indice}/_mapping", "PUT", {"properties": {"images": {"type": "keyword"}}})


def _filtrar_pendientes(indice: str, lote: list[tuple[str, dict]]) -> list[tuple[str, dict]]:
    """Devuelve solo los fragmentos cuyo _id no existe todavía en Elasticsearch."""
    if not lote:
        return []
    respuesta = peticion(
        f"{indice}/_mget?_source=false",
        "POST",
        {"ids": [clave for clave, _ in lote]},
    )
    existentes = {doc["_id"] for doc in respuesta.get("docs", []) if doc.get("found")}
    return [(clave, datos) for clave, datos in lote if clave not in existentes]


@task(name="indexar-manual", retries=2, retry_delay_seconds=5, cache_policy=NO_CACHE, task_run_name="{nombre_archivo}")
def indexar_archivo(
    archivo: Path,
    md_root: Path,
    img_root: Path,
    indice: str,
    force: bool,
    nombre_archivo: str,
    embed_lock: Lock,
) -> tuple[int, int]:
    """Indexa un único archivo Markdown en Elasticsearch."""
    logger = get_run_logger()
    fragmentos = limpiar_fragmentos(list(leer_fragmentos(archivo, md_root, img_root)))
    con_clave = [(sha256(identificador.encode()).hexdigest(), datos) for identificador, datos in fragmentos]
    indexados = 0
    omitidos = 0

    for inicio in range(0, len(con_clave), 200):
        lote = con_clave[inicio:inicio + 200]
        pendientes = lote if force else _filtrar_pendientes(indice, lote)
        omitidos += len(lote) - len(pendientes)
        if not pendientes:
            continue

        with embed_lock:
            embedder = obtener_embedder()
            vectores = embedder.embed_texts(
                [datos["text"] for _, datos in pendientes],
                show_progress_bar=False,
            )

        lineas = []
        for (clave, datos), vector in zip(pendientes, vectores, strict=True):
            lineas.extend((
                json.dumps({"index": {"_id": clave}}),
                json.dumps({**datos, "embedding": vector}),
            ))
        resultado = peticion(f"{indice}/_bulk", "POST", "\n".join(lineas) + "\n")
        if resultado["errors"]:
            raise RuntimeError(next(
                item["index"]["error"] for item in resultado["items"] if "error" in item["index"]
            ))
        indexados += len(pendientes)

    logger.info("%s: %d nuevos, %d omitidos (%d totales)", nombre_archivo, indexados, omitidos, len(con_clave))
    return indexados, omitidos


@flow(name="indexar manuales", task_runner=ThreadPoolTaskRunner(max_workers=64))
def indexar_manuales(
    markdown_dir: str = str(DEFAULT_MARKDOWN_DIR),
    images_dir: str = str(DEFAULT_IMAGES_DIR),
    url: str | None = None,
    index: str | None = None,
    force: bool = False,
    max_workers: int = 4,
) -> dict[str, int]:
    """Flujo Prefect para indexar manuales Markdown en Elasticsearch (una task por .md)."""
    logger = get_run_logger()
    md_root = Path(markdown_dir).resolve()
    img_root = Path(images_dir).resolve()
    archivos = sorted(p for p in md_root.rglob("*.md") if p.is_file())
    if not archivos:
        raise FileNotFoundError(f"No encontré manuales Markdown en {md_root}. Ejecuta primero el chunking.")

    es_url = (url or url_elasticsearch()).rstrip("/")
    nombre_indice = index or os.getenv("ELASTIC_INDEX") or "enginex-manuales"
    indice = f"{es_url}/{quote(nombre_indice, safe='')}"
    _asegurar_indice(indice, force=force)
    if force:
        logger.info("Modo force activado: índice '%s' vaciado y recreado.", index)

    workers = max(1, max_workers)
    logger.info("Indexando %d archivos con %d worker(s).", len(archivos), workers)
    embed_lock = Lock()
    indexados = 0
    omitidos = 0
    try:
        if workers == 1:
            for archivo in archivos:
                nuevos, saltados = indexar_archivo(
                    archivo=archivo,
                    md_root=md_root,
                    img_root=img_root,
                    indice=indice,
                    force=force,
                    nombre_archivo=archivo.relative_to(md_root).as_posix(),
                    embed_lock=embed_lock,
                )
                indexados += nuevos
                omitidos += saltados
        else:
            en_curso = set()
            for archivo in archivos:
                while len(en_curso) >= workers:
                    terminado = next(as_completed(list(en_curso)))
                    en_curso.remove(terminado)
                    nuevos, saltados = terminado.result()
                    indexados += nuevos
                    omitidos += saltados
                en_curso.add(
                    indexar_archivo.submit(
                        archivo=archivo,
                        md_root=md_root,
                        img_root=img_root,
                        indice=indice,
                        force=force,
                        nombre_archivo=archivo.relative_to(md_root).as_posix(),
                        embed_lock=embed_lock,
                    )
                )
            for terminado in as_completed(list(en_curso)):
                nuevos, saltados = terminado.result()
                indexados += nuevos
                omitidos += saltados

        if indexados:
            peticion(f"{indice}/_refresh", "POST")
    finally:
        liberar_embedder()

    logger.info("Indexación completada: %d nuevos, %d ya existentes omitidos.", indexados, omitidos)
    return {"archivos": len(archivos), "indexados": indexados, "omitidos": omitidos}


def _entorno_centro() -> None:
    """Carga solo los ajustes del indexador si se ejecuta desde la CLI del host."""
    fichero = Path(__file__).resolve().parents[1] / ".env"
    if not fichero.is_file():
        return
    permitidas = {"ELASTIC_URL", "ELASTIC_URLS", "ELASTIC_INDEX", "INDEXADOR_API_KEY", "ELASTIC_CA_CERT"}
    for linea in fichero.read_text(encoding="utf-8").splitlines():
        clave, _, valor = linea.partition("=")
        if clave in permitidas and valor.strip():
            os.environ.setdefault(clave, valor.strip().strip(chr(34) + chr(39)))


def main() -> None:
    _entorno_centro()
    parser = argparse.ArgumentParser(description="Indexa los manuales Markdown e imágenes en Elasticsearch.")
    parser.add_argument("--markdown-dir", type=Path, default=DEFAULT_MARKDOWN_DIR)
    parser.add_argument("--images-dir", type=Path, default=DEFAULT_IMAGES_DIR)
    parser.add_argument("--url", default=url_elasticsearch())
    parser.add_argument("--index", help="Índice de destino. Por defecto usa ELASTIC_INDEX.")
    parser.add_argument("--force", action="store_true", help="Recrea el índice desde cero. Requiere una clave de mantenimiento con permiso delete_index.")
    parser.add_argument("--workers", type=int, default=4, help="Número de workers concurrentes (default: 4).")
    parser.add_argument("--serve", action="store_true", help="Registra y deja el flujo escuchando en Prefect.")
    args = parser.parse_args()

    if args.serve:
        indexar_manuales.serve(
            name="indexar-manuales",
            parameters={
                "markdown_dir": str(args.markdown_dir),
                "images_dir": str(args.images_dir),
                "url": args.url,
                "index": args.index,
                "force": args.force,
                "max_workers": args.workers,
            },
            limit=1,
        )
    else:
        indexar_manuales(
            markdown_dir=str(args.markdown_dir),
            images_dir=str(args.images_dir),
            url=args.url,
            index=args.index,
            force=args.force,
            max_workers=args.workers,
        )


if __name__ == "__main__":
    main()
