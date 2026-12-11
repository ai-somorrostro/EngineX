import gc
import os
import time
from pathlib import Path

import torch
from sentence_transformers import SentenceTransformer

RAIZ = Path(__file__).resolve().parent.parent.parent
CACHE_DIR = RAIZ / "modelos" / "embeding"
os.environ["HF_HUB_CACHE"] = str(CACHE_DIR)


def _alias_modelo(model_id: str) -> str:
    nombre = model_id.split("/", 1)[-1].lower()
    if "qwen3" in nombre:
        return "qwen3"
    if "minilm" in nombre:
        return "minilm"
    if "embeddinggemma" in nombre:
        return "embeddinggemma"
    return nombre


def _ruta_snapshot(carpeta: Path) -> str:
    ref = carpeta / "refs" / "main"
    if ref.is_file():
        snap = carpeta / "snapshots" / ref.read_text(encoding="utf-8").strip()
        if snap.is_dir():
            return str(snap)
    snaps = sorted((carpeta / "snapshots").iterdir())
    return str(snaps[0])


def listar_modelos(cache_dir: Path = CACHE_DIR) -> list[tuple[str, str]]:
    """Detecta los modelos descargados en modelos/embeding."""
    modelos = []
    for carpeta in sorted(cache_dir.glob("models--*--*")):
        _, org, nombre = carpeta.name.split("--", 2)
        alias = _alias_modelo(f"{org}/{nombre}")
        modelos.append((alias, _ruta_snapshot(carpeta)))
    return sorted(modelos, key=lambda m: "qwen3" in m[0])


def _top_k_en_subconjunto(
    model: SentenceTransformer,
    preg_emb: torch.Tensor,
    textos: list[str],
    indices_docs: list[int],
    *,
    device: str,
    batch: int,
    es_e5: bool,
    es_gemma: bool,
    k: int,
    bloque_docs: int,
    mostrar_progreso: bool,
) -> list[list[tuple[int, float]]]:
    top_vals = None
    top_idx = None
    docs_prompt = "document" if es_gemma else None
    for inicio in range(0, len(indices_docs), bloque_docs):
        lote_idx = indices_docs[inicio:inicio + bloque_docs]
        tramo = [textos[i] for i in lote_idx]
        docs_in = [f"passage: {t}" for t in tramo] if es_e5 else tramo
        docs_emb = model.encode(
            docs_in,
            batch_size=batch,
            prompt_name=docs_prompt,
            normalize_embeddings=True,
            show_progress_bar=mostrar_progreso,
            convert_to_tensor=True,
        ).to(device=device, dtype=torch.float32)

        scores = preg_emb @ docs_emb.T
        k_local = min(k, len(tramo))
        vals, pos_local = torch.topk(scores, k=k_local, dim=1)
        mapa_idx = torch.tensor(lote_idx, device=device, dtype=torch.long)
        idxs = mapa_idx[pos_local]

        if top_vals is None:
            top_vals, top_idx = vals, idxs
        else:
            comb_vals = torch.cat([top_vals, vals], dim=1)
            comb_idx = torch.cat([top_idx, idxs], dim=1)
            sel_vals, pos = torch.topk(comb_vals, k=min(k, comb_vals.shape[1]), dim=1)
            top_vals = sel_vals
            top_idx = torch.gather(comb_idx, 1, pos)

        del docs_emb, scores, vals, idxs

    if top_vals is None or top_idx is None:
        return [[] for _ in range(preg_emb.shape[0])]
    return [
        [(int(idx), float(val)) for idx, val in zip(fila_idx, fila_val)]
        for fila_idx, fila_val in zip(top_idx.tolist(), top_vals.tolist())
    ]


def top_k_similares(
    ruta_modelo: str,
    textos: list[str],
    preguntas: list[str],
    k: int = 3,
    bloque_docs: int = 4096,
    grupos_docs: list | None = None,
    grupos_preguntas: list | None = None,
    al_completar=None,
    al_medir=None,
) -> list[list[tuple[int, float]]]:
    """Carga un modelo, vectoriza textos por bloques (opcionalmente filtrando por grupo) y devuelve el top k."""
    if not preguntas:
        return []
    device = "cuda" if torch.cuda.is_available() else "cpu"
    nombre = ruta_modelo.lower()
    es_qwen = "qwen3" in nombre
    es_gemma = "embeddinggemma" in nombre
    es_e5 = "e5" in nombre
    kwargs = {"dtype": torch.float16, "low_cpu_mem_usage": True} if es_qwen and device == "cuda" else {}
    if es_qwen and device == "cuda":
        kwargs["device_map"] = "cuda:0"
    model = SentenceTransformer(
        ruta_modelo,
        device=None if "device_map" in kwargs else device,
        local_files_only=True,
        model_kwargs=kwargs,
    )

    try:
        preg_in = [f"query: {p}" for p in preguntas] if es_e5 else preguntas
        batch = 32 if "8b" in nombre else 64

        with torch.inference_mode():
            preg_emb = model.encode(
                preg_in,
                batch_size=batch,
                prompt_name="query" if (es_qwen or es_gemma) else None,
                normalize_embeddings=True,
                show_progress_bar=False,
                convert_to_tensor=True,
            ).to(device=device, dtype=torch.float32)

            if grupos_docs is None or grupos_preguntas is None:
                t_inicio = time.perf_counter()
                res = _top_k_en_subconjunto(
                    model,
                    preg_emb,
                    textos,
                    list(range(len(textos))),
                    device=device,
                    batch=batch,
                    es_e5=es_e5,
                    es_gemma=es_gemma,
                    k=k,
                    bloque_docs=bloque_docs,
                    mostrar_progreso=True,
                )
                if al_medir is not None:
                    vram = torch.cuda.memory_reserved() / (1024 ** 3) if torch.cuda.is_available() else 0.0
                    al_medir(time.perf_counter() - t_inicio, [vram] if vram else [])
                if al_completar is not None:
                    al_completar(list(range(len(preguntas))), res)
                return res

            docs_por_grupo: dict = {}
            for idx, grupo in enumerate(grupos_docs):
                docs_por_grupo.setdefault(grupo, []).append(idx)

            pregs_por_grupo: dict = {}
            for idx, grupo in enumerate(grupos_preguntas):
                pregs_por_grupo.setdefault(grupo, []).append(idx)

            resultados: list[list[tuple[int, float]]] = [[] for _ in preguntas]
            grupos = list(pregs_por_grupo.items())
            for num_grupo, (grupo, idx_pregs) in enumerate(grupos, 1):
                idx_docs = docs_por_grupo.get(grupo, [])
                if not idx_docs:
                    continue
                print(f"  [{num_grupo}/{len(grupos)}] {grupo}: {len(idx_pregs)} pregunta(s) vs {len(idx_docs)} chunks")
                t_inicio = time.perf_counter()
                sub_res = _top_k_en_subconjunto(
                    model,
                    preg_emb[idx_pregs],
                    textos,
                    idx_docs,
                    device=device,
                    batch=batch,
                    es_e5=es_e5,
                    es_gemma=es_gemma,
                    k=k,
                    bloque_docs=bloque_docs,
                    mostrar_progreso=False,
                )
                for pos_preg, top_k in zip(idx_pregs, sub_res):
                    resultados[pos_preg] = top_k
                if al_medir is not None:
                    vram = torch.cuda.memory_reserved() / (1024 ** 3) if torch.cuda.is_available() else 0.0
                    al_medir(time.perf_counter() - t_inicio, [vram] if vram else [])
                if al_completar is not None:
                    al_completar(idx_pregs, sub_res)
            return resultados
    finally:
        del model
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
