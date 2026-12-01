#!/usr/bin/env python3
import argparse, logging, os, threading, time
from pathlib import Path

os.environ.setdefault("TRITON_CACHE_DIR", "/tmp/triton")

import torch
from PIL import Image
from prefect import flow, get_run_logger, task
from prefect.cache_policies import NO_CACHE
from prefect.futures import as_completed
from prefect.task_runners import ThreadPoolTaskRunner
from transformers import AutoModel

BASE = Path(__file__).resolve().parent.parent
IMG_DIR = BASE / "data" / "images"
VERIFICADAS = IMG_DIR / "verificadas.csv"
MODEL_DIR = BASE / "modelos_decision" / "modelos" / "d1-2B"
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


@task(cache_policy=NO_CACHE, task_run_name="{nombre}")
def limpiar_modelo(
    nombre: str,
    imagenes: list[Path],
    model,
    batch_size: int,
    estado: dict,
    gpu_lock: threading.Lock,
    io_lock: threading.Lock,
):
    logger = get_run_logger()
    marca, modelo, *_ = (*nombre.split("/"), "", "")
    g_mod = e_mod = 0

    for i in range(0, len(imagenes), batch_size):
        lote, reqs, descartadas = [], [], []
        for p in imagenes[i:i + batch_size]:
            with Image.open(p) as im:
                w, h = im.size
                if max(w, h) / max(1, min(w, h)) >= 190:
                    descartadas.append(p)
                    continue
                rgb = im.convert("RGB")
            lote.append(p)
            reqs.append(({"marca": marca, "modelo": modelo}, PREGUNTA, [rgb]))

        outs = []
        if reqs:
            with gpu_lock:
                outs = model.system_one_batch(reqs)

        with io_lock:
            for p in descartadas:
                p.unlink()
                estado["eliminadas"] += 1
                e_mod += 1
                estado["quedan"] -= 1

            if lote:
                with VERIFICADAS.open("a", encoding="utf-8") as f_out:
                    for img, out in zip(lote, outs):
                        if out["answers"]["guardar"]["choice"] == "si":
                            f_out.write(f"{img.name}\n")
                            estado["guardadas"] += 1
                            g_mod += 1
                        else:
                            img.unlink()
                            estado["eliminadas"] += 1
                            e_mod += 1
                        estado["quedan"] -= 1

    with io_lock:
        procesadas = estado["guardadas"] + estado["eliminadas"]
        seg_por_img = (time.perf_counter() - estado["inicio"]) / procesadas if procesadas else 0.015
        eta_s = int(seg_por_img * estado["quedan"])
        h, rem = divmod(eta_s, 3600)
        m, s = divmod(rem, 60)
        eta = f"{h}h {m}mins {s}s" if h else f"{m}mins {s}s"
        logger.info(f"{nombre} {len(imagenes)} imagenes {g_mod} guardadas/{e_mod} eliminadas")
        logger.info(f"{procesadas} procesadas quedan:{estado['quedan']} ({eta})")


@flow(name="rag-limpieza-imagenes", task_runner=ThreadPoolTaskRunner(max_workers=16))
def limpieza_imagenes(max_workers: int = 4, batch_size: int = 512):
    task_log = logging.getLogger("prefect.task_runs")
    if not any(getattr(f, "_no_finished", False) for f in task_log.filters):
        flt = lambda r: "Finished in state Completed()" not in r.getMessage()
        flt._no_finished = True
        task_log.addFilter(flt)
    logger = get_run_logger()
    workers = max(1, max_workers)
    if not VERIFICADAS.exists() or VERIFICADAS.stat().st_size == 0:
        VERIFICADAS.write_text("imagen\n", encoding="utf-8")
    hechas = set(VERIFICADAS.read_text(encoding="utf-8").splitlines()) - {"imagen", ""}

    grupos: dict[str, list[Path]] = {}
    for p in sorted(IMG_DIR.rglob("*")):
        if p.suffix.lower() in EXTS and p.name not in hechas:
            nombre = p.relative_to(IMG_DIR).parent.as_posix()
            grupos.setdefault(nombre, []).append(p)

    estado = {"guardadas": 0, "eliminadas": 0, "quedan": sum(len(v) for v in grupos.values())}
    logger.info(f"Coches: {len(grupos)} | Pendientes: {estado['quedan']} | Ya verificadas: {len(hechas)} | batch={batch_size}")
    if not grupos:
        return

    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = torch.bfloat16 if device == "cuda" else torch.float32
    model = AutoModel.from_pretrained(str(MODEL_DIR), trust_remote_code=True, dtype=dtype).to(device)

    gpu_lock, io_lock = threading.Lock(), threading.Lock()
    try:
        estado["inicio"] = time.perf_counter()
        en_curso = []
        for nombre, imagenes in grupos.items():
            while len(en_curso) >= workers:
                terminado = next(as_completed(en_curso))
                en_curso.remove(terminado)
                terminado.result()
            en_curso.append(
                limpiar_modelo.submit(nombre, imagenes, model, batch_size, estado, gpu_lock, io_lock)
            )
        for terminado in as_completed(en_curso):
            terminado.result()
    finally:
        del model
        if torch.cuda.is_available():
            torch.cuda.empty_cache()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=4, help="Carpetas en paralelo (default: 4).")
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
