import csv
import json
import math
import re
from pathlib import Path

BASE = Path(__file__).resolve().parent
CSV_DATOS = BASE / "datos.csv"
CSV_RESULTADOS = BASE / "resultadosbenchmarks.csv"
JSON_TIEMPOS = BASE / "tiempos_vram.json"

_RE_CELDA = re.compile(r"^\[([^\s|\]]+)\s*\|\s*([0-9.eE+-]+)\]$")


def _parsear_celda(valor: str) -> tuple[str, float] | None:
    m = _RE_CELDA.match((valor or "").strip())
    if not m:
        return None
    return m.group(1), float(m.group(2))


def _leer_datos(ruta: Path = CSV_DATOS) -> tuple[list[str], list[dict[str, str]]]:
    with ruta.open("r", newline="", encoding="utf-8") as f:
        filas_raw = list(csv.reader(f, skipinitialspace=True))
    cols = [c.strip() for c in filas_raw[0]]
    filas = [{c: v.strip() for c, v in zip(cols, r)} for r in filas_raw[1:]]
    return cols, filas


def cargar_telemetria(ruta: Path = JSON_TIEMPOS) -> dict[str, dict]:
    if not ruta.is_file():
        return {}
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def registrar_telemetria(alias: str, tiempo_s: float, vram_gb: list[float], ruta: Path = JSON_TIEMPOS) -> None:
    datos = cargar_telemetria(ruta)
    prev = datos.get(alias, {})
    vrams = list(prev.get("vram_gb", [])) + [float(v) for v in vram_gb]
    datos[alias] = {
        "tiempo_s": float(prev.get("tiempo_s", 0.0)) + float(tiempo_s),
        "vram_gb": vrams,
    }
    ruta.write_text(json.dumps(datos, indent=2), encoding="utf-8")


def calcular_metricas_modelo(filas: list[dict[str, str]], alias: str, k: int = 3, telemetria: dict | None = None) -> dict[str, str]:
    recalls, precisions, mrrs, ndcgs, maps, sims = [], [], [], [], [], []

    for fila in filas:
        gt = (fila.get("numero_chunk") or "").strip()
        pares = [_parsear_celda(fila.get(f"{alias}-top{r}", "")) for r in range(1, k + 1)]
        pares = [p for p in pares if p is not None]
        if not pares or not gt:
            continue

        chunks = [c for c, _ in pares]
        hits = [1 if c == gt else 0 for c in chunks]
        sims.append(pares[0][1])

        recalls.append(1.0 if any(hits) else 0.0)
        precisions.append(sum(hits) / len(chunks))

        rr = next((1.0 / idx for idx, h in enumerate(hits, 1) if h), 0.0)
        mrrs.append(rr)
        ndcgs.append(sum(h / math.log2(idx + 1) for idx, h in enumerate(hits, 1)))
        maps.append(sum((sum(hits[:idx]) / idx) * h for idx, h in enumerate(hits, 1)))

    n = len(recalls)
    info = telemetria or {}
    vrams = info.get("vram_gb") or []
    tiempo = info.get("tiempo_s")

    return {
        f"Recall@{k}": f"{sum(recalls) / n:.4f}" if n else "N/A",
        f"Precision@{k}": f"{sum(precisions) / n:.4f}" if n else "N/A",
        f"MRR@{k}": f"{sum(mrrs) / n:.4f}" if n else "N/A",
        f"NDCG@{k}": f"{sum(ndcgs) / n:.4f}" if n else "N/A",
        f"MAP@{k}": f"{sum(maps) / n:.4f}" if n else "N/A",
        "Similarity score": f"{sum(sims) / n:.4f}" if n else "N/A",
        "Vram media": f"{sum(vrams) / len(vrams):.2f} GB" if vrams else "N/A",
        "Tiempo de ejecucion": f"{tiempo:.2f} s" if tiempo is not None else "N/A",
        "Evaluadas": f"{n}/{len(filas)}",
    }


def generar_resultados(
    ruta_datos: Path = CSV_DATOS,
    ruta_salida: Path = CSV_RESULTADOS,
    ruta_tiempos: Path = JSON_TIEMPOS,
    k: int = 3,
) -> Path:
    cols, filas = _leer_datos(ruta_datos)
    aliases = []
    for col in cols:
        if col.endswith("-top1"):
            aliases.append(col[:-5])

    telemetria = cargar_telemetria(ruta_tiempos)
    por_modelo = {
        alias: calcular_metricas_modelo(filas, alias, k=k, telemetria=telemetria.get(alias))
        for alias in aliases
    }

    metricas = [
        f"Recall@{k}",
        f"Precision@{k}",
        f"MRR@{k}",
        f"NDCG@{k}",
        f"MAP@{k}",
        "Similarity score",
        "Vram media",
        "Tiempo de ejecucion",
        "Evaluadas",
    ]
    tmp = ruta_salida.with_suffix(".csv.tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        escritor = csv.DictWriter(f, fieldnames=["metrica", *aliases])
        escritor.writeheader()
        for metrica in metricas:
            fila_out = {"metrica": metrica}
            for alias in aliases:
                fila_out[alias] = por_modelo[alias][metrica]
            escritor.writerow(fila_out)
    tmp.replace(ruta_salida)
    return ruta_salida


if __name__ == "__main__":
    salida = generar_resultados()
    print(salida.read_text(encoding="utf-8"))
