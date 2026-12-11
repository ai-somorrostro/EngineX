import argparse
import csv
import gc
import os
import signal
import sys
from pathlib import Path
from urllib.parse import quote

BASE = Path(__file__).resolve().parent
RAIZ = BASE.parent.parent
sys.path[:0] = [str(RAIZ), str(BASE)]

import generar_preguntas
from cargarembeding import listar_modelos, top_k_similares
from rag.elastic import peticion, url_elasticsearch
from rag.retrieval_chat import parar_llama
from resultados import generar_resultados, registrar_telemetria

ELASTIC_URL = url_elasticsearch()
INDICE = os.getenv("ELASTIC_INDEX", "enginex-manuales")
CSV_DATOS = BASE / "datos.csv"


def cargar_chunks_elastic() -> list[dict]:
    """Descarga todos los chunks de texto indexados en Elasticsearch."""
    base = ELASTIC_URL.rstrip("/")
    datos = peticion(
        f"{base}/{quote(INDICE, safe='')}/_search?scroll=2m",
        "POST",
        {"size": 1000, "sort": ["_doc"], "_source": ["make", "model", "year", "manual", "text"]},
    )
    scroll_id = datos.get("_scroll_id")
    hits = list(datos["hits"]["hits"])
    try:
        while True:
            lote = peticion(f"{base}/_search/scroll", "POST", {"scroll": "2m", "scroll_id": scroll_id})
            scroll_id = lote.get("_scroll_id", scroll_id)
            nuevos = lote["hits"]["hits"]
            if not nuevos:
                break
            hits.extend(nuevos)
    finally:
        if scroll_id:
            try:
                peticion(f"{base}/_search/scroll", "DELETE", {"scroll_id": scroll_id})
            except Exception:
                pass
    return [h for h in hits if (h.get("_source") or {}).get("text", "").strip()]


def leer_csv(ruta: Path) -> tuple[list[str], list[dict[str, str]]]:
    with ruta.open("r", newline="", encoding="utf-8") as f:
        filas_raw = list(csv.reader(f, skipinitialspace=True))
    columnas = [c.strip() for c in filas_raw[0]]
    filas = []
    for row in filas_raw[1:]:
        if len(row) > len(columnas):
            extra = len(row) - len(columnas)
            row = [",".join(row[:extra + 1]), *row[extra + 1:]]
        filas.append({col: val.strip() for col, val in zip(columnas, row)})
    return columnas, filas


def guardar_csv(ruta: Path, columnas: list[str], filas: list[dict[str, str]]) -> None:
    tmp = ruta.with_suffix(".csv.tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        escritor = csv.DictWriter(f, fieldnames=columnas)
        escritor.writeheader()
        escritor.writerows(filas)
    tmp.replace(ruta)


def _clave_coche(marca: str, modelo: str, anio) -> tuple[str, str, str]:
    return (marca.strip().lower(), modelo.strip().lower(), str(anio or "").strip())


def main() -> None:
    parser = argparse.ArgumentParser(description="Evalúa los modelos de embeddings sobre datos.csv.")
    parser.add_argument("--modelo", help="Evalúa solo el alias indicado (ej. embeddinggemma, minilm, qwen3).")
    args = parser.parse_args()

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(128 + signal.SIGTERM))
    parar_llama()
    columnas, filas = leer_csv(CSV_DATOS)
    modelos = listar_modelos()
    if args.modelo:
        modelos = [(a, r) for a, r in modelos if a == args.modelo]
        if not modelos:
            raise SystemExit(f"No se encontró el modelo '{args.modelo}' en modelos/embeding.")
    pendientes_por_modelo = {}
    for alias, _ in modelos:
        for col in (f"{alias}-top1", f"{alias}-top2", f"{alias}-top3"):
            if col not in columnas:
                columnas.append(col)
        pendientes_por_modelo[alias] = [
            i for i, fila in enumerate(filas) if not (fila.get(f"{alias}-top1") or "").strip()
        ]

    if not any(pendientes_por_modelo.values()):
        print(f"Todos los modelos ya están evaluados en {CSV_DATOS}.")
        return

    filtrar_por_coche = all(col in columnas for col in ("marca", "modelo", "anio"))
    grupos_todas = (
        [_clave_coche(f["marca"], f["modelo"], f["anio"]) for f in filas]
        if filtrar_por_coche
        else None
    )
    indices_pendientes_totales = {i for idxs in pendientes_por_modelo.values() for i in idxs}
    grupos_activos = (
        {grupos_todas[i] for i in indices_pendientes_totales}
        if grupos_todas is not None
        else None
    )

    hits = cargar_chunks_elastic()
    chunk_ids: list[str] = []
    textos: list[str] = []
    grupos_docs: list[tuple[str, str, str]] | None = [] if filtrar_por_coche else None
    for h in hits:
        src = h["_source"]
        clave = _clave_coche(src.get("make", ""), src.get("model", ""), src.get("year"))
        if grupos_activos is not None and clave not in grupos_activos:
            continue
        chunk_ids.append(generar_preguntas.numero_chunk(h))
        textos.append(" ".join(src["text"].split()))
        if grupos_docs is not None:
            grupos_docs.append(clave)
    del hits
    generar_preguntas._MAPA_GLOBAL = None
    gc.collect()
    print(f"Cargados {len(filas)} preguntas y {len(textos)} chunks de Elasticsearch.")

    for alias, model_id in modelos:
        pendientes = pendientes_por_modelo[alias]
        if not pendientes:
            print(f"\nSaltando {alias}: ya completo en {CSV_DATOS}.")
            continue

        print(f"\nEvaluando {alias} ({len(pendientes)}/{len(filas)} preguntas pendientes)...")
        pregs_pend = [filas[i]["pregunta"] for i in pendientes]
        grupos_pend = [grupos_todas[i] for i in pendientes] if grupos_todas is not None else None

        def _guardar_grupo(pos_locales: list[int], sub_res: list[list[tuple[int, float]]], _alias=alias, _pend=pendientes):
            for pos_local, top3 in zip(pos_locales, sub_res):
                fila = filas[_pend[pos_local]]
                for rank, (idx, sim) in enumerate(top3, 1):
                    fila[f"{_alias}-top{rank}"] = f"[{chunk_ids[idx]} | {sim:.4f}]"
            guardar_csv(CSV_DATOS, columnas, filas)
            generar_resultados()

        top_k_similares(
            model_id,
            textos,
            pregs_pend,
            k=3,
            grupos_docs=grupos_docs,
            grupos_preguntas=grupos_pend,
            al_completar=_guardar_grupo,
            al_medir=lambda dt, vrams, _alias=alias: registrar_telemetria(_alias, dt, vrams),
        )
        print(f"Modelo {alias} guardado en {CSV_DATOS}.")


if __name__ == "__main__":
    main()
