"""Consultas y agregaciones de catálogo sobre Elasticsearch."""

import re

from rag.infra.elastic import buscar_elasticsearch


def listar_coches(url, indice, marca=None):
    """Agrupa los fragmentos por marca, modelo y año."""
    campos = ("make", "model", "year")
    grupos = {"size": 200, "sources": [{campo: {"terms": {"field": campo}}} for campo in campos]}
    consulta = {"size": 0, "aggs": {"coches": {"composite": grupos}}}
    if marca:
        consulta["query"] = {"term": {"make": marca.strip().lower()}}
    while True:
        datos = buscar_elasticsearch(url, indice, consulta)["aggregations"]["coches"]
        for grupo in datos["buckets"]:
            yield grupo["key"], grupo["doc_count"]
        if not datos.get("after_key") or not datos["buckets"]:
            break
        grupos["after"] = datos["after_key"]


def manuales_del_modelo(url, indice, marca, modelo):
    """Devuelve los años y variantes de modelo disponibles en Elasticsearch."""
    manuales = {}
    compacto = modelo.replace("-", "")
    alias_mazda = marca == "mazda" and modelo in {"3", "mazda-3", "mazda3"}
    for coche, _ in listar_coches(url, indice, marca):
        nombre = coche["model"]
        es_mazda3 = alias_mazda and (
            nombre in {"3", "mazda-3", "mazda3"} or nombre.startswith(("mazda3-", "mazda-3-"))
        )
        if nombre.replace("-", "") == compacto or es_mazda3:
            manuales.setdefault(coche["year"], set()).add(nombre)
    return manuales


def agregacion_catalogo(url: str, indice: str, *, marca: str | None = None, agrupar_por: str = "year") -> list[dict]:
    """Ejecuta agregaciones en Elasticsearch para contar fragmentos y manuales por marca, modelo o año."""
    campo_map = {"marca": "make", "make": "make", "modelo": "model", "model": "model", "anio": "year", "year": "year"}
    campo = campo_map.get(agrupar_por.lower(), "year")
    consulta: dict = {
        "size": 0,
        "aggs": {
            "grupos": {
                "terms": {"field": campo, "size": 50, "order": {"_key": "desc" if campo == "year" else "asc"}},
                "aggs": {
                    "manuales_distintos": {"cardinality": {"field": "manual"}},
                    "paginas_distintas": {"cardinality": {"field": "document_page"}},
                },
            }
        },
    }
    if marca:
        consulta["query"] = {"term": {"make": marca.strip().lower()}}
    datos = buscar_elasticsearch(url, indice, consulta)
    buckets = datos.get("aggregations", {}).get("grupos", {}).get("buckets", [])
    return [
        {
            campo: b["key"],
            "fragmentos": b["doc_count"],
            "manuales": b["manuales_distintos"]["value"],
            "paginas": b["paginas_distintas"]["value"],
        }
        for b in buckets
    ]


def mostrar_catalogo(coches, pregunta=""):
    """Imprime las combinaciones disponibles filtradas opcionalmente por marca mencionada."""
    marcas = {coche["make"] for coche, _ in coches}
    mencionadas = {marca for marca in marcas if re.search(rf"\b{re.escape(marca)}\b", pregunta.casefold())}
    resultados = [
        f"{coche['make']} {coche['model']} {coche['year']}: {total} fragmentos"
        for coche, total in coches if not mencionadas or coche["make"] in mencionadas
    ]
    print("\n".join(resultados) or "No hay manuales para esa marca.")
