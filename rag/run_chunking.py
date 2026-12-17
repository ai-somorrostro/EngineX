import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from os.path import relpath
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote

from prefect import flow, get_run_logger, task
from prefect.cache_policies import NO_CACHE
from prefect.deployments import run_deployment
from prefect.futures import as_completed
from prefect.task_runners import ThreadPoolTaskRunner

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rag.chunking import chunk_text
from rag.kafka_producer import crear_producer, publicar_chunks
from rag.loader import csv_sections, image_folder, pdf_sections

ROOT = Path(__file__).resolve().parent.parent
LIMPIEZA_DEPLOYMENT = "rag-limpieza-imagenes/limpieza-imagenes"


def input_files(data: Path):
    for folder, extension, source in (("docs", ".pdf", "manual_pdf"), ("csv", ".csv", "csv_datos")):
        root = data / folder
        for path in sorted(root.rglob("*")):
            if not path.is_file() or path.suffix.lower() != extension:
                continue
            relative = path.relative_to(root)
            if folder == "csv" and relative.parent == Path("."):
                brand = path.stem.removesuffix("-specifications")
                if (data / "docs" / brand).is_dir():
                    relative = Path(brand) / relative
            yield path, relative.with_suffix(".md"), source


def write_markdown(path, target, source, document_id, image_dir, size, overlap):
    if source == "manual_pdf":
        if image_dir is not None:
            relative = Path(document_id).relative_to("docs")
            image_dir = image_folder(relative, image_dir)
        sections = pdf_sections(path, image_dir)
    else:
        sections = csv_sections(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    count = 0
    chunks_kafka = []
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=target.parent, prefix=".chunking-", delete=False
        ) as output:
            temporary = Path(output.name)
            output.write(f"# {path.stem}\n\n")
            for section, location in sections:
                if isinstance(section, Path):
                    url = quote(relpath(section, start=target.parent))
                    location["image_path"] = url
                    fragments = [f"![Imagen de la página {location['page']}]({url})"]
                else:
                    fragments = chunk_text(section, size, overlap)
                for part, fragment in enumerate(fragments, start=1):
                    unit = f"p{location['page']}" if "page" in location else f"r{location['row']}"
                    if "image_id" in location:
                        unit += f"-img-{location['image_id']}"
                    metadata = {
                        "id": f"{document_id}#{unit}-{part}",
                        "document_id": document_id,
                        "title": path.stem,
                        "source": source,
                        **location,
                    }
                    encoded = json.dumps(metadata, ensure_ascii=False).replace("--", r"\u002d\u002d")
                    count += 1
                    output.write(f"## Chunk {count}\n\n<!-- {encoded} -->\n\n{fragment}\n\n---\n\n")
                    chunks_kafka.append({**metadata, "content": fragment})
        if not count:
            raise ValueError("El documento no tiene texto ni imágenes incrustadas")
        temporary.replace(target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return count, chunks_kafka


@task(retries=2, retry_delay_seconds=10, cache_policy=NO_CACHE, task_run_name="{path.name}")
def process_file(path, target, source, document_id, image_dir, size, overlap, producer=None, pool=None, topic=None) -> int:
    logger = get_run_logger()
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=target.parent, prefix=".pendiente-", delete=False) as reserva:
        pendiente = Path(reserva.name)
    try:
        if pool is not None:
            from rag.run_chunking import write_markdown as _write_markdown

            count, chunks_kafka = pool.submit(
                _write_markdown, path, pendiente, source, document_id, image_dir, size, overlap
            ).result()
        else:
            count, chunks_kafka = write_markdown(
                path, pendiente, source, document_id, image_dir, size, overlap
            )
        sent = 0
        if producer is not None and chunks_kafka:
            subcarpeta = target.parent.name if target.parent.name != "markdown" else ""
            opciones_kafka = {"topic": topic} if topic else {}
            sent = publicar_chunks(producer, chunks_kafka, subcarpeta=subcarpeta, **opciones_kafka)
        pendiente.replace(target)
    finally:
        pendiente.unlink(missing_ok=True)
    logger.info(f"SUCCESS {path.stem} {count} fragmentos | kafka={sent}")
    return count


@flow(name="rag-chunking", task_runner=ThreadPoolTaskRunner(max_workers=16))
def chunking_flow(
    force: bool = False,
    chunk_size: int = 800,
    overlap: int = 100,
    pdf_path: str | None = None,
    text_only: bool = False,
    enviar_kafka: bool = True,
    max_workers: int = 2,
    data_dir: str | None = None,
    output_dir: str | None = None,
) -> int:
    logger = get_run_logger()
    data = Path(data_dir).resolve() if data_dir else (ROOT / "data").resolve()
    output = Path(output_dir) if output_dir else data / "markdown"
    selection = Path(pdf_path).resolve() if pdf_path else None
    files = [entry for entry in input_files(data) if selection is None or entry[0].resolve() == selection]
    if not files:
        logger.warning("No hay PDF o CSV que coincidan en docs y csv")
        return 1
    targets = [target for _, target, _ in files]
    if len(set(targets)) != len(targets):
        logger.error("Hay archivos que darían lugar al mismo Markdown")
        return 1

    producer = None
    if enviar_kafka:
        try:
            producer = crear_producer()
        except Exception as error:
            raise RuntimeError("No se pudo iniciar el productor Kafka") from error

    image_dir = None if text_only else data / "images"
    pendientes = []
    for path, relative, source in files:
        target = output / relative
        if target.exists() and not force:
            logger.warning(f"Saltando {target} (ya existe)")
            continue
        pendientes.append((path, target, source))

    failed = False
    procesados_ok = 0
    workers = max(1, max_workers)
    if workers == 1:
        for path, target, source in pendientes:
            try:
                logger.info(f"Procesando {path.name}")
                process_file(
                    path, target, source, path.relative_to(data).as_posix(),
                    image_dir, chunk_size, overlap, producer=producer,
                )
                procesados_ok += 1
            except Exception as error:
                logger.error(f"{path}: {error}")
                failed = True
    else:
        en_curso = {}
        with ProcessPoolExecutor(max_workers=workers) as pool:
            for path, target, source in pendientes:
                while len(en_curso) >= workers:
                    terminado = next(as_completed(list(en_curso)))
                    ruta = en_curso.pop(terminado)
                    try:
                        terminado.result()
                        procesados_ok += 1
                    except Exception as error:
                        logger.error(f"{ruta}: {error}")
                        failed = True
                logger.info(f"Procesando {path.name}")
                fut = process_file.submit(
                    path, target, source, path.relative_to(data).as_posix(),
                    image_dir, chunk_size, overlap, producer=producer, pool=pool,
                )
                en_curso[fut] = path

            for terminado in as_completed(list(en_curso)):
                ruta = en_curso.pop(terminado)
                try:
                    terminado.result()
                    procesados_ok += 1
                except Exception as error:
                    logger.error(f"{ruta}: {error}")
                    failed = True

    if procesados_ok and not text_only:
        try:
            run_deployment(name=LIMPIEZA_DEPLOYMENT, timeout=0, as_subflow=False)
            logger.info(f"Lanzado deployment {LIMPIEZA_DEPLOYMENT}")
        except Exception as error:
            logger.warning(f"No se pudo lanzar {LIMPIEZA_DEPLOYMENT}: {error}")
    return int(failed)


def main() -> int:
    parser = argparse.ArgumentParser(description="Convierte PDF y CSV de data a Markdown.")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--output-dir", type=Path, help="Por defecto, markdown dentro de data.")
    parser.add_argument("--file", type=Path, help="Procesa solo un fichero de docs o csv.")
    parser.add_argument("--force", action="store_true", help="Regenera los Markdown existentes.")
    parser.add_argument("--chunk-size", type=int, default=800)
    parser.add_argument("--overlap", type=int, default=100)
    parser.add_argument("--text-only", action="store_true", help="Omite la extracción de imágenes.")
    parser.add_argument("--workers", type=int, default=2, help="Archivos en paralelo (default: 2).")
    parser.add_argument("--no-kafka", action="store_true", help="Genera Markdown sin publicar en Kafka.")
    parser.add_argument("--serve", action="store_true", help="Registra y deja el flujo escuchando en Prefect.")
    args = parser.parse_args()
    if not 0 <= args.overlap < args.chunk_size:
        parser.error("--overlap debe ser menor que --chunk-size y como mínimo 0")

    if args.serve:
        chunking_flow.serve(name="chunking-manual", parameters={"enviar_kafka": not args.no_kafka})
        return 0

    return chunking_flow(
        force=args.force,
        chunk_size=args.chunk_size,
        overlap=args.overlap,
        pdf_path=str(args.file) if args.file else None,
        text_only=args.text_only,
        enviar_kafka=not args.no_kafka,
        max_workers=args.workers,
        data_dir=str(args.data_dir),
        output_dir=str(args.output_dir) if args.output_dir else None,
    )


if __name__ == "__main__":
    raise SystemExit(main())
