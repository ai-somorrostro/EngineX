#!/usr/bin/env python3
"""Ejecuta las consultas de docs/plataforma/consultas contra Elasticsearch.

Uso:
    python scripts/plataforma/consultas.py                 # todas
    python scripts/plataforma/consultas.py 02-manuales...  # una
    python scripts/plataforma/consultas.py --limite 5

Credenciales (en .env o en el entorno):
    ES_URL           por defecto https://127.0.0.1:9200
    ES_CA_CERT       ruta a certs/ca.crt
    DEV_API_KEY      clave de solo lectura (id:api_key o base64)
    ELASTIC_INDEX    índice de los manuales si se usa uno distinto al inicial

Las consultas con la clave `paginacion` ejecutan una segunda página con
`search_after` a partir del último resultado de la primera.
"""

from __future__ import annotations

import argparse
from base64 import b64encode
import json
import os
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
CONSULTAS = RAIZ / "docs" / "plataforma" / "consultas"


def cargar_env() -> None:
    """Carga .env sin dependencias externas; no sobreescribe el entorno."""
    fichero = RAIZ / ".env"
    if not fichero.is_file():
        return
    for linea in fichero.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        os.environ.setdefault(clave.strip(), valor.strip().strip('"').strip("'"))


def cliente():
    from elasticsearch import Elasticsearch

    url = os.getenv("ES_URL", "https://127.0.0.1:9200")
    opciones: dict = {"hosts": [url], "request_timeout": 60}

    ca = os.getenv("ES_CA_CERT", str(RAIZ / "certs" / "ca.crt"))
    if url.startswith("https") and Path(ca).is_file():
        opciones["ca_certs"] = ca
        opciones["verify_certs"] = True

    if url.startswith("https"):
        api_key = os.environ["DEV_API_KEY"]
        if ":" in api_key:
            api_key = b64encode(api_key.encode()).decode("ascii")
        opciones["api_key"] = api_key

    return Elasticsearch(**opciones)


def resumir(nombre: str, respuesta: dict, limite: int = 3) -> None:
    total = respuesta.get("hits", {}).get("total", {})
    if isinstance(total, dict):
        total = f"{total.get('value')} ({total.get('relation')})"
    print(f"\n### {nombre}")
    print(f"total: {total}")

    for hit in respuesta.get("hits", {}).get("hits", [])[:limite]:
        fuente = hit.get("_source", {})
        print(f"- score={hit.get('_score')} {json.dumps(fuente, ensure_ascii=False)[:400]}")
        if hit.get("highlight"):
            print(f"  highlight: {json.dumps(hit['highlight'], ensure_ascii=False)[:400]}")

    aggs = respuesta.get("aggregations")
    if aggs:
        print(json.dumps(aggs, ensure_ascii=False, indent=2)[:4000])


def ejecutar(es, fichero: Path, limite: int) -> None:
    datos = json.loads(fichero.read_text(encoding="utf-8"))
    indice = datos["index"]
    if indice == "enginex-manuales":
        indice = os.getenv("ELASTIC_INDEX") or indice
    cuerpo = dict(datos["body"])
    paginacion = datos.pop("paginacion", None)

    try:
        respuesta = es.search(index=indice, body=cuerpo)
    except Exception as error:  # noqa: BLE001 - se muestra el error real al usuario
        print(f"\n### {fichero.name}\nERROR: {error}")
        return

    resumir(fichero.name, respuesta, limite=limite)

    if paginacion and respuesta.get("hits", {}).get("hits"):
        ultimo = respuesta["hits"]["hits"][-1]["sort"]
        cuerpo_pagina = dict(cuerpo)
        cuerpo_pagina["search_after"] = ultimo
        try:
            siguiente = es.search(index=indice, body=cuerpo_pagina)
        except Exception as error:  # noqa: BLE001
            print(f"ERROR en la segunda página: {error}")
            return
        print(f"-- segunda página con search_after={json.dumps(ultimo)}")
        resumir(f"{fichero.name} (página 2)", siguiente, limite=limite)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("consulta", nargs="?", help="Nombre o prefijo del fichero JSON")
    parser.add_argument("--limite", type=int, default=3, help="Resultados a mostrar por consulta")
    args = parser.parse_args()

    cargar_env()
    ficheros = sorted(CONSULTAS.glob("*.json"))
    if args.consulta:
        ficheros = [f for f in ficheros if args.consulta in f.name]
    if not ficheros:
        print(f"No hay consultas en {CONSULTAS}", file=sys.stderr)
        return 1

    es = cliente()
    for fichero in ficheros:
        ejecutar(es, fichero, args.limite)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
