import csv
import json
import random
import re
import signal
import string
import subprocess
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent
RAIZ = BASE.parent.parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from rag.retrieval_chat import llama_pid, llamar_llm_con_metricas, parar_llama, precargar_modelo

CSV_ORIGEN = RAIZ / "modelos_embeding" / "benchmark" / "datos.csv"
CSV_LOCAL = BASE / "datos.csv"
RES_CSV = BASE / "resultados.csv"
STATS_JSON = BASE / "tiempos_vram.json"
CHAT_DIR = RAIZ / "modelos" / "chat"
COLS_BASE = ["marca", "modelo", "anio", "texto", "pregunta", "numero_chunk"]


def esquema_ranking(etiquetas: list[str]) -> dict:
    n = len(etiquetas)
    return {
        "type": "object",
        "properties": {
            "evaluaciones": {
                "type": "array",
                "minItems": n,
                "maxItems": n,
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string", "enum": etiquetas},
                        "respuesta": {"type": "integer", "enum": [0, 1, 2]},
                        "ranking": {"type": "integer", "minimum": 1, "maximum": n},
                    },
                    "required": ["id", "respuesta", "ranking"],
                },
            }
        },
        "required": ["evaluaciones"],
    }


def listar_modelos() -> list[tuple[str, Path]]:
    return sorted(
        (p.stem, p)
        for p in CHAT_DIR.glob("*.gguf")
        if p.is_file() and not p.name.endswith("-mmproj.gguf")
    )


def cargar_o_inicializar_csv() -> tuple[list[str], list[dict[str, str]]]:
    if CSV_LOCAL.is_file() and CSV_LOCAL.stat().st_size > 0:
        with CSV_LOCAL.open("r", newline="", encoding="utf-8") as f:
            raw = list(csv.reader(f, skipinitialspace=True))
        if raw:
            cols = [c.strip() for c in raw[0]]
            filas = [{c: v.strip() for c, v in zip(cols, r)} for r in raw[1:]]
            return cols, filas

    with CSV_ORIGEN.open("r", newline="", encoding="utf-8") as f:
        raw = list(csv.reader(f, skipinitialspace=True))
    cols_orig = [c.strip() for c in raw[0]]
    filas = [
        {c: dict(zip(cols_orig, r)).get(c, "").strip() for c in COLS_BASE}
        for r in raw[1:]
    ]
    guardar_csv(COLS_BASE, filas)
    return list(COLS_BASE), filas


def guardar_csv(cols: list[str], filas: list[dict[str, str]]) -> None:
    tmp = CSV_LOCAL.with_suffix(".csv.tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(filas)
    tmp.replace(CSV_LOCAL)


def vram_nvidia_smi() -> float | None:
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            text=True,
        )
        return int(out.strip().splitlines()[0]) / 1024
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def vram_proceso(pid: int | None, vram_base: float | None) -> float | None:
    """Devuelve la VRAM en GB usada solo por el proceso llama-server (o delta sobre vram_base)."""
    if pid is not None:
        try:
            out = subprocess.check_output(
                ["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"],
                text=True,
            )
            for linea in out.strip().splitlines():
                partes = [p.strip() for p in linea.split(",")]
                if len(partes) == 2 and partes[0].isdigit() and int(partes[0]) == pid:
                    return int(partes[1]) / 1024
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    vram_total = vram_nvidia_smi()
    if vram_total is not None and vram_base is not None:
        return max(0.0, vram_total - vram_base)
    return vram_total


def cargar_stats() -> dict[str, dict[str, float]]:
    if not STATS_JSON.is_file():
        return {}
    try:
        return json.loads(STATS_JSON.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def guardar_stats(stats: dict[str, dict[str, float]]) -> None:
    tmp = STATS_JSON.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(stats, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(STATS_JSON)


def generar_resultados(
    modelos: list[tuple[str, Path]],
    cols: list[str],
    filas: list[dict[str, str]],
    stats: dict[str, dict[str, float]],
) -> None:
    aliases = [alias for alias, _ in modelos]
    jueces_por_autor: dict[str, list[str]] = {}
    for col in cols:
        m = re.fullmatch(r"eval_(.+)_a_(.+)_resp", col)
        if m:
            juez, autor = m.group(1), m.group(2)
            jueces_por_autor.setdefault(autor, []).append(juez)

    n_modelos = len(modelos)
    metricas_orden = [
        "% correctas (2)",
        "% no lo sabe (1)",
        "% incorrectas (0)",
        "% sin alucinar (1 o 2)",
        "Comprension media",
        "Puntos comprension",
        "% correctas (sin autoeval)",
        "Comprension media (sin autoeval)",
        "Tokens/s medio",
        "Primer token (TTFT)",
        "Vram media",
        "Vram pico",
        "Velocidad media",
        "Tiempo de ejecucion",
        "Respondidas",
        "Evaluaciones",
    ]
    tabla: dict[str, dict[str, str]] = {m: {"metrica": m} for m in metricas_orden}

    for alias in aliases:
        evals: list[tuple[str, int, int]] = []
        for juez in jueces_por_autor.get(alias, []):
            col_r = f"eval_{juez}_a_{alias}_resp"
            col_c = f"eval_{juez}_a_{alias}_comp"
            for f in filas:
                rv, cv = f.get(col_r, ""), f.get(col_c, "")
                if rv in ("0", "1", "2") and cv.isdigit():
                    evals.append((juez, int(rv), int(cv)))

        total = len(evals)
        if total:
            c2 = sum(1 for _, r, _ in evals if r == 2)
            c1 = sum(1 for _, r, _ in evals if r == 1)
            c0 = sum(1 for _, r, _ in evals if r == 0)
            puntos = sum(c for _, _, c in evals)
            comp_media = puntos / total
            tabla["% correctas (2)"][alias] = f"{c2 / total * 100:.2f}% ({c2}/{total})"
            tabla["% no lo sabe (1)"][alias] = f"{c1 / total * 100:.2f}% ({c1}/{total})"
            tabla["% incorrectas (0)"][alias] = f"{c0 / total * 100:.2f}% ({c0}/{total})"
            tabla["% sin alucinar (1 o 2)"][alias] = f"{(c2 + c1) / total * 100:.2f}%"
            tabla["Comprension media"][alias] = f"{comp_media:.2f} / {n_modelos}"
            tabla["Puntos comprension"][alias] = f"{puntos} / {total * n_modelos}"
        else:
            for m in (
                "% correctas (2)",
                "% no lo sabe (1)",
                "% incorrectas (0)",
                "% sin alucinar (1 o 2)",
                "Comprension media",
                "Puntos comprension",
            ):
                tabla[m][alias] = "N/A"

        sin_auto = [(r, c) for j, r, c in evals if j != alias]
        if sin_auto:
            sa_total = len(sin_auto)
            sa_c2 = sum(1 for r, _ in sin_auto if r == 2)
            sa_comp = sum(c for _, c in sin_auto) / sa_total
            tabla["% correctas (sin autoeval)"][alias] = f"{sa_c2 / sa_total * 100:.2f}% ({sa_c2}/{sa_total})"
            tabla["Comprension media (sin autoeval)"][alias] = f"{sa_comp:.2f} / {n_modelos}"
        else:
            tabla["% correctas (sin autoeval)"][alias] = "N/A"
            tabla["Comprension media (sin autoeval)"][alias] = "N/A"

        st = stats.get(alias, {})
        tabla["Tokens/s medio"][alias] = f"{st['tokens_por_seg']:.2f} tok/s" if "tokens_por_seg" in st else "N/A"
        tabla["Primer token (TTFT)"][alias] = f"{st['ttft_medio']:.2f} s" if "ttft_medio" in st else "N/A"
        tabla["Vram media"][alias] = f"{st['vram_media']:.2f} GB" if "vram_media" in st else "N/A"
        tabla["Vram pico"][alias] = f"{st['vram_pico']:.2f} GB" if "vram_pico" in st else "N/A"
        tabla["Velocidad media"][alias] = f"{st['velocidad_media']:.2f} s/resp" if "velocidad_media" in st else "N/A"
        tabla["Tiempo de ejecucion"][alias] = f"{st['tiempo_ejecucion']:.2f} s" if "tiempo_ejecucion" in st else "N/A"

        respondidas = sum(1 for f in filas if f.get(f"resp_{alias}"))
        tabla["Respondidas"][alias] = f"{respondidas}/{len(filas)}"
        tabla["Evaluaciones"][alias] = str(total)

    tmp = RES_CSV.with_suffix(".csv.tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["metrica", *aliases])
        w.writeheader()
        w.writerows(tabla.values())
    tmp.replace(RES_CSV)


def responder_pregunta(ruta: Path, fila: dict[str, str]) -> tuple[str, dict]:
    coche = f"{fila['marca']} {fila['modelo']} {fila['anio']}".strip()
    mensajes = [
        {
            "role": "system",
            "content": (
                "Responde en español de forma clara y breve usando únicamente el fragmento del manual. "
                "Si el fragmento no contiene información suficiente para responder, indícalo claramente."
            ),
        },
        {
            "role": "user",
            "content": f"Vehículo: {coche}\nPregunta: {fila['pregunta']}\n\nFragmento:\n{fila['texto']}",
        },
    ]
    return llamar_llm_con_metricas(str(ruta), mensajes, temperature=0, num_predict=3072, timeout=180)


def evaluar_ranking(
    ruta: Path,
    juez: str,
    fila: dict[str, str],
    autores: list[str],
) -> dict[str, tuple[int, int]]:
    orden = list(autores)
    random.Random(f"{juez}:{fila['numero_chunk']}").shuffle(orden)
    etiquetas = list(string.ascii_uppercase[: len(orden)])
    etiqueta_a_autor = dict(zip(etiquetas, orden))
    n = len(orden)

    bloque_resps = "\n\n".join(
        f"--- Respuesta {etq} ---\n{fila[f'resp_{autor}']}"
        for etq, autor in etiqueta_a_autor.items()
    )
    mensajes = [
        {
            "role": "system",
            "content": (
                f"Evalúa de forma objetiva las {n} respuestas anónimas dadas a la pregunta usando el chunk del manual. "
                "No sabes qué modelo escribió cada una. Devuelve solo JSON con 'evaluaciones', una entrada por cada id "
                f"({', '.join(etiquetas)}):\n"
                "- respuesta: 2 si es correcta según el chunk, 1 si indica que no puede saberlo porque no aparece en el chunk, 0 si es incorrecta.\n"
                f"- ranking: ordena TODAS las respuestas de peor a mejor asignando un número único del 1 al {n} "
                f"(1 = la peor, {n} = la mejor, sin empates)."
            ),
        },
        {
            "role": "user",
            "content": (
                f"Pregunta: {fila['pregunta']}\n\n"
                f"Chunk:\n{fila['texto']}\n\n"
                f"Respuestas:\n{bloque_resps}"
            ),
        },
    ]
    esquema = esquema_ranking(etiquetas)
    bruto = ""
    for temp, fmt in ((0, esquema), (0.2, esquema), (0.2, None)):
        bruto, _ = llamar_llm_con_metricas(
            str(ruta), mensajes, formato=fmt, temperature=temp, num_predict=4096, timeout=180
        )
        m = re.search(r"\{.*\}", bruto, re.S)
        if not m:
            continue
        try:
            items = json.loads(m.group(0))["evaluaciones"]
            por_id = {it["id"]: (int(it["respuesta"]), int(it["ranking"])) for it in items}
            if set(por_id) == set(etiquetas) and sorted(r for _, r in por_id.values()) == list(range(1, n + 1)):
                return {etiqueta_a_autor[etq]: vals for etq, vals in por_id.items()}
        except (ValueError, KeyError, TypeError):
            pass
    raise ValueError(f"JSON de ranking inválido: {bruto!r}")


def main() -> None:
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(128 + signal.SIGTERM))
    modelos = listar_modelos()
    cols, filas = cargar_o_inicializar_csv()
    stats = cargar_stats()

    for alias, _ in modelos:
        col = f"resp_{alias}"
        if col not in cols:
            cols.append(col)
    for juez, _ in modelos:
        for autor, _ in modelos:
            for suf in ("resp", "comp"):
                col = f"eval_{juez}_a_{autor}_{suf}"
                if col not in cols:
                    cols.append(col)

    try:
        # Fase 1: cada modelo responde todas las preguntas en español
        for alias, ruta in modelos:
            col = f"resp_{alias}"
            pendientes = [i for i, f in enumerate(filas) if not f.get(col)]
            if not pendientes:
                continue
            print(f"\n[Respuestas] Cargando {alias} ({len(pendientes)}/{len(filas)} pendientes)...")
            vram_base = vram_nvidia_smi()
            precargar_modelo(str(ruta))
            pid_llama = llama_pid()
            tiempos_q: list[float] = []
            vrams_q: list[float] = []
            ttfts_q: list[float] = []
            tps_q: list[float] = []
            t_total_ini = time.monotonic()
            try:
                for n, idx in enumerate(pendientes, 1):
                    t_q = time.monotonic()
                    resp_texto, m_llm = responder_pregunta(ruta, filas[idx])
                    filas[idx][col] = resp_texto
                    tiempos_q.append(time.monotonic() - t_q)
                    if m_llm.get("ttft_s") is not None:
                        ttfts_q.append(m_llm["ttft_s"])
                    if m_llm.get("tokens_por_seg") is not None:
                        tps_q.append(m_llm["tokens_por_seg"])
                    vram = vram_proceso(pid_llama, vram_base)
                    if vram is not None:
                        vrams_q.append(vram)
                    guardar_csv(cols, filas)
                    print(f"  {alias} [{n}/{len(pendientes)}] chunk {filas[idx]['numero_chunk']}")
            finally:
                parar_llama()
                if tiempos_q:
                    entrada = stats.setdefault(alias, {})
                    n_prev = int(entrada.get("muestras", 0))
                    n_new = len(tiempos_q)
                    # Si es una reanudación parcial (no empieza desde 0), acumulamos con lo previo
                    if len(pendientes) == len(filas):
                        n_prev = 0
                        entrada["tiempo_ejecucion"] = time.monotonic() - t_total_ini
                    else:
                        entrada["tiempo_ejecucion"] = entrada.get("tiempo_ejecucion", 0.0) + (time.monotonic() - t_total_ini)
                    n_tot = n_prev + n_new
                    entrada["muestras"] = n_tot
                    entrada["velocidad_media"] = (
                        entrada.get("velocidad_media", 0.0) * n_prev + sum(tiempos_q)
                    ) / n_tot
                    if ttfts_q:
                        n_ttft_prev = int(entrada.get("muestras_ttft", n_prev if "ttft_medio" in entrada else 0))
                        n_ttft_tot = n_ttft_prev + len(ttfts_q)
                        entrada["ttft_medio"] = (
                            entrada.get("ttft_medio", 0.0) * n_ttft_prev + sum(ttfts_q)
                        ) / n_ttft_tot
                        entrada["muestras_ttft"] = n_ttft_tot
                    if tps_q:
                        n_tps_prev = int(entrada.get("muestras_tps", n_prev if "tokens_por_seg" in entrada else 0))
                        n_tps_tot = n_tps_prev + len(tps_q)
                        entrada["tokens_por_seg"] = (
                            entrada.get("tokens_por_seg", 0.0) * n_tps_prev + sum(tps_q)
                        ) / n_tps_tot
                        entrada["muestras_tps"] = n_tps_tot
                    if vrams_q:
                        v_media_new = sum(vrams_q) / len(vrams_q)
                        if n_prev > 0 and "vram_media" in entrada:
                            entrada["vram_media"] = (entrada["vram_media"] * n_prev + v_media_new * len(vrams_q)) / (n_prev + len(vrams_q))
                            entrada["vram_pico"] = max(entrada.get("vram_pico", 0.0), max(vrams_q))
                        else:
                            entrada["vram_media"] = v_media_new
                            entrada["vram_pico"] = max(vrams_q)
                    guardar_stats(stats)
                    generar_resultados(modelos, cols, filas, stats)

        # Si hay evaluaciones antiguas en escala 1..10, limpiarlas para rehacer el ranking 1..N
        n_modelos = len(modelos)
        hay_escala_antigua = any(
            col.endswith("_comp") and f.get(col, "").isdigit() and int(f[col]) > n_modelos
            for col in cols if col.startswith("eval_")
            for f in filas
        )
        if hay_escala_antigua:
            print(f"\n[Evaluación] Detectadas notas antiguas (> {n_modelos}); limpiando eval_* para calcular ranking 1..{n_modelos}...")
            for f in filas:
                for col in cols:
                    if col.startswith("eval_"):
                        f[col] = ""
            guardar_csv(cols, filas)

        # Fase 2: evaluación cruzada ciega por ranking (1 = peor .. N = mejor)
        autores = [alias for alias, _ in modelos]
        for juez, ruta in modelos:
            pendientes = [
                i for i, f in enumerate(filas)
                if any(
                    not f.get(f"eval_{juez}_a_{autor}_resp") or not f.get(f"eval_{juez}_a_{autor}_comp")
                    for autor in autores
                )
            ]
            if not pendientes:
                continue
            print(f"\n[Evaluación] Cargando {juez} ({len(pendientes)} preguntas por rankear)...")
            precargar_modelo(str(ruta))
            try:
                for n, idx in enumerate(pendientes, 1):
                    res_fila = evaluar_ranking(ruta, juez, filas[idx], autores)
                    for autor, (r_val, c_val) in res_fila.items():
                        filas[idx][f"eval_{juez}_a_{autor}_resp"] = str(r_val)
                        filas[idx][f"eval_{juez}_a_{autor}_comp"] = str(c_val)
                    guardar_csv(cols, filas)
                    generar_resultados(modelos, cols, filas, stats)
                    resumen = ", ".join(f"{a}: r={r}/rank={c}" for a, (r, c) in res_fila.items())
                    print(f"  {juez} [{n}/{len(pendientes)}] chunk {filas[idx]['numero_chunk']} -> {resumen}")
            finally:
                parar_llama()
                generar_resultados(modelos, cols, filas, stats)
    finally:
        parar_llama()

    generar_resultados(modelos, cols, filas, stats)
    print(f"\nBenchmark completado y guardado en {CSV_LOCAL} y {RES_CSV}")


if __name__ == "__main__":
    main()
