import csv
import json
import os
import random
import re
import signal
import sys
from hashlib import sha256
from pathlib import Path

BASE = Path(__file__).resolve().parent
RAIZ = BASE.parent.parent
sys.path[:0] = [str(RAIZ), str(BASE)]

from cargarchat import cargar_chat, descargar_chat, generar_pregunta
from rag.elastic import buscar_elasticsearch, url_elasticsearch

ELASTIC_URL = url_elasticsearch()
INDICE = os.getenv("ELASTIC_INDEX", "enginex-manuales")
CSV_SALIDA = BASE / "datos.csv"
MARKDOWN_DIR = RAIZ / "data" / "markdown"
_MAPA_GLOBAL: dict[str, str] | None = None


def _mapa_global_chunks() -> dict[str, str]:
    """Asigna un número de chunk único y determinista (1..N) a todos los manuales."""
    global _MAPA_GLOBAL
    if _MAPA_GLOBAL is None:
        mapa: dict[str, str] = {}
        contador = 0
        for archivo in sorted(p for p in MARKDOWN_DIR.rglob("*.md") if p.is_file()):
            for bloque in archivo.read_text(encoding="utf-8").split("\n\n---\n\n"):
                num = re.search(r"^##\s+Chunk\s+(\d+)\b", bloque, re.M)
                meta = re.search(r"^<!--\s*(\{.*\})\s*-->", bloque, re.M)
                if num and meta:
                    datos = json.loads(meta[1])
                    if "image_id" in datos:
                        continue
                    contador += 1
                    clave = sha256(datos["id"].encode()).hexdigest()
                    mapa[clave] = str(contador)
        _MAPA_GLOBAL = mapa
    return _MAPA_GLOBAL


def numero_chunk(hit: dict) -> str:
    """Devuelve el número de chunk global estandarizado para comparar modelos entre sí."""
    return _mapa_global_chunks().get(hit["_id"], hit["_id"])


def chunks_aleatorios(cantidad: int) -> list[dict]:
    """Recupera chunks aleatorios desde Elasticsearch evitando textos muy cortos."""
    vistos, elegidos = set(), []
    for _ in range(10):
        if len(elegidos) >= cantidad:
            break
        consulta = {
            "size": min(max(cantidad * 3, 50), 500),
            "_source": ["make", "model", "year", "manual", "page", "text"],
            "query": {"function_score": {"random_score": {"seed": random.randint(1, 10**9), "field": "_seq_no"}}},
        }
        hits = buscar_elasticsearch(ELASTIC_URL, INDICE, consulta)["hits"]["hits"]
        if not hits:
            break
        for hit in hits:
            texto = " ".join(hit["_source"].get("text", "").split())
            if hit["_id"] not in vistos and len(texto) >= 80:
                vistos.add(hit["_id"])
                elegidos.append(hit)
                if len(elegidos) == cantidad:
                    break
    return elegidos


def contexto_cercano(hit: dict, max_chars: int = 1200) -> str:
    """Obtiene un poco de contexto de páginas cercanas del mismo manual."""
    origen = hit["_source"]
    pagina = origen.get("page")
    if not origen.get("manual") or pagina is None:
        return ""
    consulta = {
        "size": 6,
        "sort": ["_doc"],
        "_source": ["text"],
        "query": {"bool": {"filter": [
            {"term": {"manual": origen["manual"]}},
            {"range": {"page": {"gte": max(1, pagina - 1), "lte": pagina + 1}}},
        ]}},
    }
    hits = buscar_elasticsearch(ELASTIC_URL, INDICE, consulta)["hits"]["hits"]
    textos = [h["_source"]["text"] for h in hits if h["_id"] != hit["_id"]]
    return "\n".join(textos)[:max_chars]


def main() -> None:
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(128 + signal.SIGTERM))
    cantidad = int(input("¿Cuántas preguntas generar? [50]: ").strip() or 50)
    cliente = cargar_chat()
    try:
        chunks = chunks_aleatorios(cantidad)

        with CSV_SALIDA.open("w", newline="", encoding="utf-8") as f:
            escritor = csv.DictWriter(
                f, fieldnames=["marca", "modelo", "anio", "texto", "pregunta", "numero_chunk"]
            )
            escritor.writeheader()
            for i, hit in enumerate(chunks, 1):
                origen = hit["_source"]
                texto = " ".join(origen["text"].split())
                num = numero_chunk(hit)
                pregunta = generar_pregunta(cliente, texto, contexto_cercano(hit), origen)
                escritor.writerow({
                    "marca": origen.get("make", ""),
                    "modelo": origen.get("model", ""),
                    "anio": origen.get("year") or "",
                    "texto": texto,
                    "numero_chunk": num,
                    "pregunta": pregunta,
                })
                f.flush()
                print(f"[{i}/{len(chunks)}] Chunk {num}: {pregunta}")
    finally:
        descargar_chat(cliente)


if __name__ == "__main__":
    main()
