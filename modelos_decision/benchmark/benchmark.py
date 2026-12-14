#!/usr/bin/env python3
"""Benchmark para comparar modelos de clasificación de imágenes de manuales."""

import base64
import csv
import os
import subprocess
import sys
import time
from pathlib import Path

import requests
import torch
from PIL import Image

# Rutas principales
BENCH_DIR = Path(__file__).resolve().parent
DECISION_DIR = BENCH_DIR.parent
MODELS_DIR = DECISION_DIR.parent / "modelos" / "decision"

DATA_DIR = BENCH_DIR / "data"
IMG_DIR = DATA_DIR / "images"
SRC_CSV = DATA_DIR / "etiquetas.csv"
OUT_CSV = DATA_DIR / "benchmark.csv"
RES_CSV = DATA_DIR / "resultadosbenchmarks.csv"

LLAMA_DIR = DECISION_DIR / "llama.cpp" / "llama-b12892"
CUDART_DIR = DECISION_DIR / "llama.cpp" / "cudart-llama-b12892-bin-ubuntu-cuda-12.8-x64"
LLAMA_URL = "http://127.0.0.1:18080"

# Configuración de evaluación
LLAMA_MODELS = [
    ("d1-2B", "d1-2B-BF16.gguf", "mmproj-d1-2B-BF16.gguf"),
    ("d1-Omni-2B", "d1-Omni-2B-BF16.gguf", "mmproj-d1-Omni-2B-BF16.gguf"),
]
BATCH_SIZES = [32, 64, 128, 256, 512, 1024]
GUARDAR_CADA = 25

QUESTIONS = {
    "guardar": {
        "type": "choice",
        "instructions": "Image extracted from a car PDF. Keep as useful car information or discard as decorative/irrelevant?",
        "criteria": {
            "si": "Useful manual or brochure illustration: car exterior/interior, parts, stalks, tools, clips, dashboard icons/symbols, safety/ADAS diagrams, or any technical illustration.",
            "no": "Purely decorative or empty PDF artifact: shadows, gradients, solid color blocks, page borders, dividers, or abstract filler with no vehicle/technical meaning.",
        },
    }
}


def cargar_rgb(ruta: Path) -> Image.Image:
    with Image.open(ruta) as img:
        return img.convert("RGB")


def ruta_imagen(row: dict) -> Path:
    return IMG_DIR / row["marca"] / row["modelo"] / row["imagen"]


def hay_pendientes(rows: list[dict], *cols: str) -> bool:
    return any(not r.get(col) for col in cols for r in rows)


def cargar_filas() -> list[dict]:
    origen = OUT_CSV if OUT_CSV.exists() else SRC_CSV
    with origen.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def guardar_csv(rows: list[dict]) -> None:
    if not rows:
        return
    with OUT_CSV.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def vram_nvidia_smi() -> float:
    out = subprocess.check_output(
        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
        text=True,
    )
    return int(out.strip().splitlines()[0]) / 1024


def guardar_resultados(rows: list[dict], name: str, tiempos: list[float], vrams: list[float], pico: float, t_total: float) -> None:
    validas = [r for r in rows if r.get(name) in ("si", "no") and r.get("importante") in ("si", "no")]
    metricas = {
        "Vram media": f"{sum(vrams) / len(vrams):.2f} GB" if vrams else "N/A",
        "Vram pico": f"{pico:.2f} GB" if vrams else "N/A",
        "Velocidad media": f"{sum(tiempos) / len(tiempos):.3f} s/img" if tiempos else "N/A",
        "Tiempo de ejecucion": f"{t_total:.2f} s" if tiempos else "N/A",
        "% acierto": f"{sum(r[name] == r['importante'] for r in validas)}/{len(validas)}" if validas else "0/0",
        "modelo no yo si": str(sum(r[name] == "no" and r["importante"] == "si" for r in validas)),
        "modelo si yo no": str(sum(r[name] == "si" and r["importante"] == "no" for r in validas)),
    }

    tabla = {}
    if RES_CSV.exists():
        with RES_CSV.open(newline="", encoding="utf-8") as f:
            for rr in csv.DictReader(f):
                limpia = {k.strip(): v.strip() for k, v in rr.items()}
                tabla[limpia["metrica"]] = limpia

    for metrica, valor in metricas.items():
        tabla.setdefault(metrica, {"metrica": metrica})[name] = valor

    res_rows = list(tabla.values())
    cols = list(dict.fromkeys(k for rr in res_rows for k in rr))
    with RES_CSV.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=cols)
        writer.writeheader()
        writer.writerows(res_rows)


def correr_modelo(rows: list[dict], name: str, predict_batch, batch_size: int = 1, use_torch_vram: bool = False) -> None:
    for r in rows:
        r.setdefault(name, "")

    pendientes = [r for r in rows if not r[name]]
    if not pendientes:
        return
    if len(pendientes) < len(rows):
        print(f"[{name}] Reanudando {len(pendientes)}/{len(rows)} pendientes (tiempos solo sobre las pendientes).")

    tiempos, vrams = [], []
    pico, vram_cache = 0.0, 0.0
    if use_torch_vram and torch.cuda.is_available():
        torch.cuda.reset_peak_memory_stats()

    t_total = time.perf_counter()
    hechas = 0
    try:
        for i in range(0, len(pendientes), batch_size):
            lote = pendientes[i : i + batch_size]
            t0 = time.perf_counter()
            elecciones = predict_batch(lote)

            if use_torch_vram and torch.cuda.is_available():
                torch.cuda.synchronize()
                vram = torch.cuda.memory_allocated() / 1024**3
                pico = torch.cuda.max_memory_allocated() / 1024**3
            else:
                if hechas == 0 or (hechas + len(lote)) // GUARDAR_CADA > hechas // GUARDAR_CADA:
                    vram_cache = vram_nvidia_smi()
                vram, pico = vram_cache, max(pico, vram_cache)

            dt = (time.perf_counter() - t0) / len(lote)
            for row, eleccion in zip(lote, elecciones):
                row[name] = eleccion
                tiempos.append(dt)
                vrams.append(vram)

            hechas += len(lote)
            if batch_size > 1 or hechas % GUARDAR_CADA == 0 or hechas == len(pendientes):
                guardar_csv(rows)

            if batch_size == 1:
                r = lote[0]
                print(f"[{name} {hechas}/{len(pendientes)}] {r['marca']}/{r['modelo']} -> real={r['importante']} | {name}={r[name]}")
            else:
                print(f"[{name} {hechas}/{len(pendientes)}]")
    finally:
        guardar_csv(rows)

    guardar_resultados(rows, name, tiempos, vrams, pico, time.perf_counter() - t_total)


def esperar_llama(proc: subprocess.Popen, timeout_s: float = 60.0) -> None:
    limite = time.monotonic() + timeout_s
    while time.monotonic() < limite:
        if proc.poll() is not None:
            raise RuntimeError(f"llama-server terminó antes de estar listo (código {proc.returncode}).")
        try:
            if requests.get(f"{LLAMA_URL}/health", timeout=1).ok:
                return
        except requests.RequestException:
            pass
        time.sleep(0.5)
    raise TimeoutError(f"llama-server no respondió en {timeout_s:.0f}s.")


def evaluar_clef(rows: list[dict]) -> None:
    if not hay_pendientes(rows, "clef-flash"):
        return

    clef_dir = MODELS_DIR / "clef-flash"
    sys.path.insert(0, str(clef_dir))
    from joint_schema_model import load_release_model, systemone

    device = "cuda" if torch.cuda.is_available() else "cpu"
    model, processor = load_release_model(str(clef_dir), device=device)

    def pred(lote):
        r = lote[0]
        res = systemone(model, processor, {
            "model": "clef-flash",
            "state": {"marca": r["marca"], "modelo": r["modelo"]},
            "images": [cargar_rgb(ruta_imagen(r))],
            "questions": QUESTIONS,
        })
        return [res["answers"]["guardar"]["choice"]]

    try:
        correr_modelo(rows, "clef-flash", pred, use_torch_vram=True)
    finally:
        del model, processor
        if torch.cuda.is_available():
            torch.cuda.empty_cache()


def evaluar_un_llama(rows: list[dict], name: str, gguf: str, mmproj: str) -> None:
    if not hay_pendientes(rows, name):
        return

    env = {**os.environ, "LD_LIBRARY_PATH": f"{LLAMA_DIR}:{CUDART_DIR}:{os.environ.get('LD_LIBRARY_PATH', '')}"}
    proc = subprocess.Popen(
        [
            str(LLAMA_DIR / "llama-server"),
            "-m", str(MODELS_DIR / gguf),
            "--mmproj", str(MODELS_DIR / mmproj),
            "-b", "8192", "-ub", "8192", "--port", "18080",
        ],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    def pred(lote):
        r = lote[0]
        b64 = base64.b64encode(ruta_imagen(r).read_bytes()).decode()
        resp = requests.post(
            f"{LLAMA_URL}/v1/systemone",
            json={
                "model": name,
                "state": {"marca": r["marca"], "modelo": r["modelo"]},
                "images": [f"data:image/png;base64,{b64}"],
                "questions": QUESTIONS,
            },
            timeout=60,
        )
        data = resp.json()
        if "answers" not in data:
            raise RuntimeError(f"Error de llama-server ({resp.status_code}): {data}")
        return [data["answers"]["guardar"]["choice"]]

    try:
        esperar_llama(proc)
        correr_modelo(rows, name, pred)
    finally:
        proc.terminate()
        proc.wait()


def evaluar_d1_hf(rows: list[dict]) -> None:
    cols_batch = [f"d1-2B-batch{b}" for b in BATCH_SIZES]
    if not hay_pendientes(rows, "d1-2B-hf", *cols_batch):
        return

    from transformers import AutoModel

    device = "cuda" if torch.cuda.is_available() else "cpu"
    d1_hf = AutoModel.from_pretrained(str(MODELS_DIR / "d1-2B"), trust_remote_code=True, dtype=torch.bfloat16).to(device)

    def pred_single(lote):
        r = lote[0]
        res = d1_hf.system_one({"marca": r["marca"], "modelo": r["modelo"]}, QUESTIONS, media=[cargar_rgb(ruta_imagen(r))])
        return [res["answers"]["guardar"]["choice"]]

    def pred_batch(lote):
        reqs = [({"marca": r["marca"], "modelo": r["modelo"]}, QUESTIONS, [cargar_rgb(ruta_imagen(r))]) for r in lote]
        return [out["answers"]["guardar"]["choice"] for out in d1_hf.system_one_batch(reqs)]

    try:
        correr_modelo(rows, "d1-2B-hf", pred_single, use_torch_vram=True)
        for bsize in BATCH_SIZES:
            correr_modelo(rows, f"d1-2B-batch{bsize}", pred_batch, batch_size=bsize, use_torch_vram=True)
    finally:
        del d1_hf
        if torch.cuda.is_available():
            torch.cuda.empty_cache()


def main() -> None:
    rows = cargar_filas()
    evaluar_clef(rows)
    for name, gguf, mmproj in LLAMA_MODELS:
        evaluar_un_llama(rows, name, gguf, mmproj)
    evaluar_d1_hf(rows)
    print(f"Resultados guardados en {RES_CSV}")


if __name__ == "__main__":
    main()
