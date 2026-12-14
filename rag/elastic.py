"""Compatibilidad hacia atrás: reexporta las utilidades de `rag.infra.elastic`."""

from rag.infra.elastic import (
    buscar_elasticsearch,
    peticion,
    url_elasticsearch,
    url_indice,
)

__all__ = [
    "buscar_elasticsearch",
    "peticion",
    "url_elasticsearch",
    "url_indice",
]
