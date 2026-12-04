#!/usr/bin/env python3
import argparse
import os
import time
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


@task(cache_policy=NO_CACHE, task_run_name="{nombre}")
def limpiar_modelo(nombre: str, imagenes: list[Path], model, batch_size: int) -> tuple[int, int]:
    marca, modelo, *_ = (*nombre.split("/"), "", "")
    guardadas = eliminadas = 0

    for i in range(0, len(imagenes), batch_size):
        lote, reqs, descartadas = [], [], []
        for p in imagenes[i:i + batch_size]:
            try:
                with Image.open(p) as im:
                    w, h = im.size
                    if max(w, h) / max(1, min(w, h)) >= 190:
                        descartadas.append(p)
                        continue
                    rgb = im.convert("RGB")
            except (OSError, ValueError):
                descartadas.append(p)
                continue
            lote.append(p)
            reqs.append(({"marca": marca, "modelo": modelo}, PREGUNTA, [rgb]))

        for p in descartadas:
            p.unlink(missing_ok=True)
            eliminadas += 1

        if not lote:
            continue

        outs = model.system_one_batch(reqs)
        nuevas = []
        for img, out in zip(lote, outs):
            if out["answers"]["guardar"]["choice"] == "si":
                nuevas.append(f"{img.name}\n")
                guardadas += 1
            else:
                img.unlink(missing_ok=True)
                eliminadas += 1
        if nuevas:
            with VERIFICADAS.open("a", encoding="utf-8") as f_out:
                f_out.writelines(nuevas)

    return guardadas, eliminadas


@flow(name="rag-limpieza-imagenes")
def limpieza_imagenes(max_workers: int = 1, batch_size: int = 512):
    del max_workers  # Mantenido por compatibilidad con parámetros previos del flow.
    logger = get_run_logger()
    if not IMG_DIR.is_dir():
        logger.info("No existe la carpeta de imágenes %s", IMG_DIR)
        return

    if not VERIFICADAS.exists() or VERIFICADAS.stat().st_size == 0:
        VERIFICADAS.write_text("imagen\n", encoding="utf-8")
    hechas = set(VERIFICADAS.read_text(encoding="utf-8").splitlines()) - {"imagen", ""}

    grupos: dict[str, list[Path]] = {}
    for p in sorted(IMG_DIR.rglob("*")):
        if p.suffix.lower() in EXTS and p.name not in hechas:
            nombre = p.relative_to(IMG_DIR).parent.as_posix()
            grupos.setdefault(nombre, []).append(p)

    quedan = sum(len(v) for v in grupos.values())
    logger.info(f"Coches: {len(grupos)} | Pendientes: {quedan} | Ya verificadas: {len(hechas)} | batch={batch_size}")
    if not grupos:
        return

    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = torch.bfloat16 if device == "cuda" else torch.float32
    model = AutoModel.from_pretrained(str(MODEL_DIR), trust_remote_code=True, dtype=dtype).to(device)

    procesadas = 0
    inicio = time.perf_counter()
    try:
        for nombre, imagenes in grupos.items():
            g_mod, e_mod = limpiar_modelo(nombre, imagenes, model, batch_size)
            procesadas += len(imagenes)
            quedan -= len(imagenes)
            seg_por_img = (time.perf_counter() - inicio) / procesadas
            eta = formatear_eta(int(seg_por_img * quedan))
            logger.info(f"{nombre} {len(imagenes)} imagenes {g_mod} guardadas/{e_mod} eliminadas")
            logger.info(f"{procesadas} procesadas quedan:{quedan} ({eta})")
    finally:
        del model
        if torch.cuda.is_available():
            torch.cuda.empty_cache()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=1, help="Argumento heredado (el flujo ejecuta secuencial en GPU).")
    parser.add_argument("--batch-size", type=int, default=512, help="Imágenes por lote (default: 512).")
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
