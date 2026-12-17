#!/usr/bin/env python3
import argparse
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

os.environ.setdefault("TRITON_CACHE_DIR", "/tmp/triton")

import torch
from PIL import Image
from prefect import flow, get_run_logger, task
from prefect.cache_policies import NO_CACHE
from transformers import AutoModel

BASE = Path(__file__).resolve().parent.parent
IMG_DIR = BASE / "data" / "images"
VERIFICADAS = IMG_DIR / "verificadas.csv"
MODEL_DIR = BASE / "modelos" / "decision" / "d1-2B"
EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}

PREGUNTA = {
    "guardar": {
        "type": "choice",
        "instructions": "Image extracted from a car PDF. Keep as useful car information or discard as decorative/irrelevant?",
        "criteria": {
            "si": "Useful manual or brochure illustration: car exterior/interior, parts, stalks, tools, clips, dashboard icons/symbols, safety/ADAS diagrams, or any technical illustration.",
            "no": "Purely decorative or empty PDF artifact: shadows, gradients, solid color blocks, page borders, dividers, or abstract filler with no vehicle/technical meaning.",
        },
    }
}


def formatear_eta(segundos: int) -> str:
    h, rem = divmod(max(0, segundos), 3600)
    m, s = divmod(rem, 60)
    return f"{h}h {m}mins {s}s" if h else f"{m}mins {s}s"


def _cargar_imagen(ruta: Path) -> Image.Image | None:
    """Abre una imagen y la descarta si es un artefacto obvio (diminuta, línea o color sólido)."""
    try:
        with Image.open(ruta) as im:
            w, h = im.size
            if min(w, h) <= 4 or max(w, h) / max(1, min(w, h)) >= 190:
                return None
            rgb = im.convert("RGB")
            if all(lo == hi for lo, hi in rgb.getextrema()):
                return None
            return rgb
    except (OSError, ValueError):
        return None


def _preparar_lote(
    pool: ThreadPoolExecutor,
    items: list[tuple[Path, str, str]],
) -> tuple[list[Path], list[tuple], list[Path]]:
    """Decodifica y filtra un lote de imágenes en paralelo en CPU."""
    rutas = [p for p, _, _ in items]
    lote, reqs, descartadas = [], [], []
    for (p, marca, modelo), rgb in zip(items, pool.map(_cargar_imagen, rutas)):
        if rgb is None:
            descartadas.append(p)
        else:
            lote.append(p)
            reqs.append(({"marca": marca, "modelo": modelo}, PREGUNTA, [rgb]))
    return lote, reqs, descartadas


@task(retries=1, retry_delay_seconds=5, cache_policy=NO_CACHE, task_run_name="lote-global")
def limpiar_lotes_globales(
    items: list[tuple[Path, str, str]],
    model,
    batch_size: int,
    logger,
) -> tuple[int, int]:
    guardadas = eliminadas = procesadas = 0
    decisiones: dict[str, bool] = {}
    pendientes: list[tuple[Path, str, str]] = []
    bloques: list[list[tuple[Path, str, str]]] = []
    for item in items:
        pendientes.append(item)
        if len(pendientes) == batch_size:
            bloques.append(pendientes)
            pendientes = []
    if pendientes:
        bloques.append(pendientes)

    total = len(items)
    inicio = time.perf_counter()

    with ThreadPoolExecutor(max_workers=8) as dec_pool, ThreadPoolExecutor(max_workers=1) as prefetch_pool:
        def _filtrar_y_preparar(bloque: list[tuple[Path, str, str]]):
            por_evaluar: list[tuple[Path, str, str]] = []
            resueltas_ok = resueltas_no = 0
            for p, marca, modelo in bloque:
                if p.name in decisiones:
                    if decisiones[p.name]:
                        resueltas_ok += 1
                    else:
                        p.unlink(missing_ok=True)
                        resueltas_no += 1
                else:
                    por_evaluar.append((p, marca, modelo))
            lote, reqs, descartadas = _preparar_lote(dec_pool, por_evaluar) if por_evaluar else ([], [], [])
            return lote, reqs, descartadas, resueltas_ok, resueltas_no

        fut_actual = prefetch_pool.submit(_filtrar_y_preparar, bloques[0])
        for idx, bloque in enumerate(bloques):
            lote, reqs, descartadas, cache_ok, cache_no = fut_actual.result()
            if idx + 1 < len(bloques):
                fut_actual = prefetch_pool.submit(_filtrar_y_preparar, bloques[idx + 1])

            guardadas += cache_ok
            eliminadas += cache_no
            for p in descartadas:
                p.unlink(missing_ok=True)
                decisiones[p.name] = False
                eliminadas += 1

            if lote:
                with torch.inference_mode():
                    outs = model.system_one_batch(reqs)

                nuevas = []
                for img, out in zip(lote, outs):
                    es_util = out["answers"]["guardar"]["choice"] == "si"
                    decisiones[img.name] = es_util
                    if es_util:
                        nuevas.append(f"{img.name}\n")
                        guardadas += 1
                    else:
                        img.unlink(missing_ok=True)
                        eliminadas += 1
                if nuevas:
                    with VERIFICADAS.open("a", encoding="utf-8") as f_out:
                        f_out.writelines(nuevas)

            procesadas += len(bloque)
            quedan = total - procesadas
            seg_por_img = (time.perf_counter() - inicio) / procesadas
            eta = formatear_eta(int(seg_por_img * quedan))
            logger.info(
                f"Lote {idx + 1}/{len(bloques)}: {procesadas}/{total} procesadas | "
                f"{guardadas} guardadas/{eliminadas} eliminadas | quedan {quedan} ({eta})"
            )

    return guardadas, eliminadas


@flow(name="rag-limpieza-imagenes")
def limpieza_imagenes(max_workers: int = 1, batch_size: int = 384):
    del max_workers  # Mantenido por compatibilidad con parámetros previos del flow.
    logger = get_run_logger()
    if not IMG_DIR.is_dir():
        logger.info("No existe la carpeta de imágenes %s", IMG_DIR)
        return

    if not VERIFICADAS.exists() or VERIFICADAS.stat().st_size == 0:
        VERIFICADAS.write_text("imagen\n", encoding="utf-8")
    hechas = set(VERIFICADAS.read_text(encoding="utf-8").splitlines()) - {"imagen", ""}

    items: list[tuple[Path, str, str]] = []
    coches: set[str] = set()
    for p in sorted(IMG_DIR.rglob("*")):
        if p.suffix.lower() in EXTS and p.name not in hechas:
            nombre = p.relative_to(IMG_DIR).parent.as_posix()
            marca, modelo, *_ = (*nombre.split("/"), "", "")
            items.append((p, marca, modelo))
            coches.add(nombre)

    logger.info(f"Coches: {len(coches)} | Pendientes: {len(items)} | Ya verificadas: {len(hechas)} | batch={batch_size}")
    if not items:
        return

    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = torch.bfloat16 if device == "cuda" else torch.float32
    model = AutoModel.from_pretrained(str(MODEL_DIR), trust_remote_code=True, dtype=dtype).to(device)

    try:
        limpiar_lotes_globales(items, model, batch_size, logger)
    finally:
        del model
        if torch.cuda.is_available():
            torch.cuda.empty_cache()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=1, help="Argumento heredado (el flujo ejecuta secuencial en GPU).")
    parser.add_argument("--batch-size", type=int, default=384, help="Imágenes por lote (default: 384).")
    parser.add_argument("--serve", action="store_true", help="Registra y deja el flujo escuchando en Prefect.")
    args = parser.parse_args()

    if args.serve:
        limpieza_imagenes.serve(
            name="limpieza-imagenes",
            parameters={"max_workers": args.workers, "batch_size": args.batch_size},
            limit=1,
        )
    else:
        limpieza_imagenes(max_workers=args.workers, batch_size=args.batch_size)
