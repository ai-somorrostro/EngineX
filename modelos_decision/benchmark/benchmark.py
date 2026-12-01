#!/usr/bin/env python3
import base64, csv, os, subprocess, sys, time
from pathlib import Path
from PIL import Image
import requests, torch

BASE = Path("/home/g6/EngineX/modelos_decision")
DATA = BASE / "benchmark" / "data"
IMG_DIR = DATA / "images"
SRC_CSV = DATA / "etiquetas.csv"
OUT_CSV = DATA / "benchmark.csv"
RES_CSV = DATA / "resultadosbenchmarks.csv"
LLAMA_DIR = BASE / "llama.cpp" / "llama-b12892"
CUDART_DIR = BASE / "llama.cpp" / "cudart-llama-b12892-bin-ubuntu-cuda-12.8-x64"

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

with (OUT_CSV if OUT_CSV.exists() else SRC_CSV).open(newline="", encoding="utf-8") as f:
    rows = list(csv.DictReader(f))


def vram_gb():
    out = subprocess.check_output(
        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], text=True
    )
    return int(out.strip().splitlines()[0]) / 1024


def guardar_csv():
    fields = list(rows[0].keys())
    with OUT_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def guardar_resultados(name, tiempos, vrams, vram_pico, t_total):
    eval_rows = [r for r in rows if r.get(name) in ("si", "no") and r["importante"] in ("si", "no")]
    aciertos = sum(r[name] == r["importante"] for r in eval_rows)
    no_si = sum(r[name] == "no" and r["importante"] == "si" for r in eval_rows)
    si_no = sum(r[name] == "si" and r["importante"] == "no" for r in eval_rows)
    metricas = {
        "Vram media": f"{sum(vrams)/len(vrams):.2f} GB" if vrams else "N/A",
        "Vram pico": f"{vram_pico:.2f} GB" if vrams else "N/A",
        "Velocidad media": f"{sum(tiempos)/len(tiempos):.3f} s/img" if tiempos else "N/A",
        "Tiempo de ejecucion": f"{t_total:.2f} s" if tiempos else "N/A",
        "% acierto": f"{aciertos}/{len(eval_rows)}" if eval_rows else "0/0",
        "modelo no yo si": str(no_si),
        "modelo si yo no": str(si_no),
    }
    if RES_CSV.exists():
        with RES_CSV.open(newline="", encoding="utf-8") as f:
            res_rows = [{k.strip(): v.strip() for k, v in rr.items()} for rr in csv.DictReader(f)]
    else:
        res_rows = [{"metrica": k} for k in metricas]
    for rr in res_rows:
        rr[name] = metricas.get(rr["metrica"], "")
    with RES_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(res_rows[0].keys()))
        w.writeheader()
        w.writerows(res_rows)


def correr_modelo(name, predict_fn, use_torch_vram=False):
    for r in rows:
        r.setdefault(name, "")
    tiempos, vrams, pico = [], [], 0.0
    if use_torch_vram and torch.cuda.is_available():
        torch.cuda.reset_peak_memory_stats()

    t_total = time.perf_counter()
    for i, r in enumerate(rows, 1):
        if r[name]:
            continue
        img_path = IMG_DIR / r["marca"] / r["modelo"] / r["imagen"]
        t0 = time.perf_counter()
        r[name] = predict_fn(img_path, r["marca"], r["modelo"])
        if use_torch_vram and torch.cuda.is_available():
            torch.cuda.synchronize()
            v = torch.cuda.memory_allocated() / 1024**3
            pico = torch.cuda.max_memory_allocated() / 1024**3
        else:
            v = vram_gb()
            pico = max(pico, v)
        tiempos.append(time.perf_counter() - t0)
        vrams.append(v)
        guardar_csv()
        print(f"[{name} {i}/{len(rows)}] {r['marca']}/{r['modelo']} -> real={r['importante']} | {name}={r[name]}")

    guardar_resultados(name, tiempos, vrams, pico, time.perf_counter() - t_total)


# 1. clef-flash
if any(not r.get("clef-flash") for r in rows):
    sys.path.insert(0, str(BASE / "modelos" / "clef-flash"))
    from joint_schema_model import load_release_model, systemone

    device = "cuda" if torch.cuda.is_available() else "cpu"
    model, processor = load_release_model(str(BASE / "modelos" / "clef-flash"), device=device)

    def pred_clef(img_path, marca, modelo):
        img = Image.open(img_path).convert("RGB")
        res = systemone(model, processor, {
            "model": "clef-flash", "state": {"marca": marca, "modelo": modelo},
            "images": [img], "questions": QUESTIONS,
        })
        return res["answers"]["guardar"]["choice"]

    correr_modelo("clef-flash", pred_clef, use_torch_vram=True)
    del model, processor
    torch.cuda.empty_cache()

# 2. Modelos GGUF con llama-server
LLAMA_MODELS = [
    ("d1-2B", "d1-2B-BF16.gguf", "mmproj-d1-2B-BF16.gguf"),
    ("d1-Omni-2B", "d1-Omni-2B-BF16.gguf", "mmproj-d1-Omni-2B-BF16.gguf"),
]
env = {**os.environ, "LD_LIBRARY_PATH": f"{LLAMA_DIR}:{CUDART_DIR}:{os.environ.get('LD_LIBRARY_PATH', '')}"}

for name, gguf, mmproj in LLAMA_MODELS:
    if all(r.get(name) for r in rows):
        continue
    proc = subprocess.Popen([
        str(LLAMA_DIR / "llama-server"),
        "-m", str(BASE / "modelos" / gguf),
        "--mmproj", str(BASE / "modelos" / mmproj),
        "-b", "8192", "-ub", "8192", "--port", "18080",
    ], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(120):
            try:
                if requests.get("http://127.0.0.1:18080/health", timeout=1).ok:
                    break
            except requests.RequestException:
                pass
            time.sleep(0.5)

        def pred_llama(img_path, marca, modelo):
            b64 = base64.b64encode(img_path.read_bytes()).decode()
            r = requests.post("http://127.0.0.1:18080/v1/systemone", json={
                "model": name, "state": {"marca": marca, "modelo": modelo},
                "images": [f"data:image/png;base64,{b64}"], "questions": QUESTIONS,
            }, timeout=60)
            res = r.json()
            if "answers" not in res:
                raise RuntimeError(f"Error de llama-server ({r.status_code}): {res}")
            return res["answers"]["guardar"]["choice"]

        correr_modelo(name, pred_llama)
    finally:
        proc.terminate()
        proc.wait()

# 3. d1-2B HuggingFace (single y batches)
BATCH_SIZES = [32, 64, 128, 256, 512, 1024]
HF_DIR = BASE / "modelos" / "d1-2B"
if any(not r.get("d1-2B-hf") or any(not r.get(f"d1-2B-batch{b}") for b in BATCH_SIZES) for r in rows):
    from transformers import AutoModel

    d1_hf = AutoModel.from_pretrained(str(HF_DIR), trust_remote_code=True, dtype=torch.bfloat16).to("cuda")

    if any(not r.get("d1-2B-hf") for r in rows):
        def pred_d1_hf(img_path, marca, modelo):
            img = Image.open(img_path).convert("RGB")
            res = d1_hf.system_one({"marca": marca, "modelo": modelo}, QUESTIONS, media=[img])
            return res["answers"]["guardar"]["choice"]

        correr_modelo("d1-2B-hf", pred_d1_hf, use_torch_vram=True)

    for bsize in BATCH_SIZES:
        col = f"d1-2B-batch{bsize}"
        if all(r.get(col) for r in rows):
            continue
        for r in rows:
            r.setdefault(col, "")
        pendientes = [r for r in rows if not r[col]]
        tiempos, vrams, pico = [], [], 0.0
        torch.cuda.reset_peak_memory_stats()
        t_total = time.perf_counter()
        for i in range(0, len(pendientes), bsize):
            lote = pendientes[i:i + bsize]
            t0 = time.perf_counter()
            reqs = [
                ({"marca": r["marca"], "modelo": r["modelo"]}, QUESTIONS,
                 [Image.open(IMG_DIR / r["marca"] / r["modelo"] / r["imagen"]).convert("RGB")])
                for r in lote
            ]
            outs = d1_hf.system_one_batch(reqs)
            torch.cuda.synchronize()
            dt = (time.perf_counter() - t0) / len(lote)
            v = torch.cuda.memory_allocated() / 1024**3
            pico = torch.cuda.max_memory_allocated() / 1024**3
            for r, out in zip(lote, outs):
                r[col] = out["answers"]["guardar"]["choice"]
                tiempos.append(dt)
                vrams.append(v)
            guardar_csv()
            print(f"[{col} {min(i + bsize, len(pendientes))}/{len(pendientes)}]")
        guardar_resultados(col, tiempos, vrams, pico, time.perf_counter() - t_total)

    del d1_hf
    torch.cuda.empty_cache()

print(f"Resultados guardados en {RES_CSV}")
