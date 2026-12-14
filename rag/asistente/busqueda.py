"""Consultas de recuperación vectorial, léxica y por filtros sobre Elasticsearch."""

import re

from rag.asistente.llm import construir_contexto
from rag.infra.elastic import buscar_elasticsearch


def buscar(url, indice, consulta):
    datos = buscar_elasticsearch(url, indice, consulta)
    return [{**hit["_source"], "puntuacion": hit.get("_score")} for hit in datos["hits"]["hits"]]


def _filtros_coche(marca=None, modelo=None, anio=None, manual=None, anio_desde=None, anio_hasta=None):
    filtros = []
    if marca:
        filtros.append({"term": {"make": marca.strip().lower()}})
    if modelo:
        filtros.append({"term": {"model": modelo.strip().lower()}})
    if anio is not None:
        filtros.append({"term": {"year": int(anio)}})
    elif anio_desde is not None or anio_hasta is not None:
        rango = {}
        if anio_desde is not None:
            rango["gte"] = int(anio_desde)
        if anio_hasta is not None:
            rango["lte"] = int(anio_hasta)
        filtros.append({"range": {"year": rango}})
    if manual:
        filtros.append({"wildcard": {"manual": f"*{manual.strip()}*"}})
    return filtros


def combinar_resultados(semanticos, palabras, k):
    puntuaciones = {}
    paginas = {}
    for resultados in (semanticos, palabras):
        for puesto, doc in enumerate(resultados, 1):
            clave = (doc["manual"], doc["page"])
            puntuaciones[clave] = puntuaciones.get(clave, 0) + 1 / (60 + puesto)
            paginas.setdefault(clave, doc)
    orden = sorted(puntuaciones, key=puntuaciones.get, reverse=True)
    return [{**paginas[clave], "puntuacion": puntuaciones[clave]} for clave in orden[:k]]


def recuperar_documentos(pregunta, marca, modelo, anio, embedder, url, indice, k=5, hibrida=False):
    """Busca páginas del coche indicado por similitud y, si se pide, por palabras."""
    vector = embedder.embed_query(pregunta)
    filtros = _filtros_coche(marca=marca, modelo=modelo, anio=anio)
    consulta = {
        "size": max(20, k) if hibrida else k,
        "collapse": {"field": "document_page"},
        "_source": ["text", "manual", "page"],
    }
    semanticos = buscar(url, indice, {**consulta, "query": {"script_score": {
        "query": {"bool": {"filter": filtros}},
        "script": {
            "source": "cosineSimilarity(params.vector, 'embedding') + 1.0",
            "params": {"vector": vector},
        },
    }}})

    pregunta_normalizada = pregunta.lower().strip()
    es_definicion_de_crucero = (
        pregunta_normalizada.startswith(("what does", "what is", "what's"))
        and "cruise control" in pregunta_normalizada
        and "adaptive" not in pregunta_normalizada
        and "speed limiter" not in pregunta_normalizada
    )
    definicion = (
        buscar(url, indice, {**consulta, "size": 1, "query": {"bool": {
            "filter": filtros,
            "must": [{"match_phrase": {"text": "cruise control system"}}],
        }}})
        if es_definicion_de_crucero
        else []
    )

    if not hibrida:
        resultados = semanticos
    else:
        palabras = buscar(url, indice, {**consulta, "query": {"bool": {
            "filter": filtros, "must": [{"match": {"text": pregunta}}],
        }}})
        resultados = combinar_resultados(semanticos, palabras, k)

    paginas = {}
    for doc in definicion + resultados:
        paginas.setdefault((doc["manual"], doc["page"]), doc)
    return list(paginas.values())[:k]


def buscar_palabras_clave(
    texto: str,
    url: str,
    indice: str,
    *,
    marca: str | None = None,
    modelo: str | None = None,
    anio: int | None = None,
    manual: str | None = None,
    frase_exacta: bool = False,
    k: int = 5,
) -> list[dict]:
    """Búsqueda léxica en Elasticsearch por palabras clave o frase exacta."""
    filtros = _filtros_coche(marca=marca, modelo=modelo, anio=anio, manual=manual)
    clausula = {"match_phrase": {"text": texto}} if frase_exacta else {"match": {"text": texto}}
    return buscar(url, indice, {
        "size": k,
        "collapse": {"field": "document_page"},
        "_source": ["text", "manual", "page", "make", "model", "year"],
        "query": {"bool": {"filter": filtros, "must": [clausula]}},
    })


def buscar_por_fecha_fuente(
    url: str,
    indice: str,
    *,
    marca: str | None = None,
    modelo: str | None = None,
    anio_desde: int | None = None,
    anio_hasta: int | None = None,
    manual: str | None = None,
    texto: str = "",
    k: int = 5,
) -> list[dict]:
    """Filtra documentos por rango de años o fuente/manual y opcionalmente por texto."""
    filtros = _filtros_coche(
        marca=marca, modelo=modelo, manual=manual, anio_desde=anio_desde, anio_hasta=anio_hasta,
    )
    booleana: dict = {"filter": filtros}
    if texto.strip():
        booleana["must"] = [{"match": {"text": texto.strip()}}]
    return buscar(url, indice, {
        "size": k,
        "collapse": {"field": "document_page"},
        "_source": ["text", "manual", "page", "make", "model", "year"],
        "query": {"bool": booleana},
    })


def ampliar_contexto(documentos, url, indice):
    """Añade los otros fragmentos de la primera página recuperada."""
    if not documentos:
        return documentos
    primero = documentos[0]
    fragmentos = buscar(url, indice, {
        "size": 12,
        "sort": ["_doc"],
        "_source": ["text"],
        "query": {"term": {"document_page": f"{primero['manual']}:{primero['page']}"}},
    })
    textos = list(dict.fromkeys([doc["text"] for doc in fragmentos] + [primero["text"]]))
    return [{**primero, "text": "\n".join(textos)[:3500]}, *documentos[1:]]


def elegir_herramienta(pregunta):
    """Clasificación rápida por reglas para el modo CLI básico."""
    texto = pregunta.casefold().strip()
    if re.search(r"\b(cars|models|manuals|coches|modelos|manuales)\b", texto) and re.search(
        r"\b(list|available|do you have|catalog|disponibles|lista)\b", texto
    ):
        return "catalogo"
    return "manual"


__all__ = [
    "ampliar_contexto",
    "buscar",
    "buscar_palabras_clave",
    "buscar_por_fecha_fuente",
    "combinar_resultados",
    "construir_contexto",
    "elegir_herramienta",
    "recuperar_documentos",
]
