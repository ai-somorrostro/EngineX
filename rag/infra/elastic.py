"""Utilidades HTTP ligeras para comunicarse con Elasticsearch sin dependencias pesadas."""

import json
import os
from urllib.parse import quote
from urllib.request import Request, urlopen


def url_elasticsearch() -> str:
    return os.getenv("ELASTIC_URL", "http://127.0.0.1:9201").rstrip("/")


def url_indice(indice: str) -> str:
    return f"{url_elasticsearch()}/{quote(indice, safe='')}"


def peticion(url: str, metodo: str = "GET", datos=None, timeout: int = 60):
    formato = "application/x-ndjson" if isinstance(datos, str) else "application/json"
    cabeceras = {"Content-Type": formato}
    if clave := os.getenv("ELASTIC_API_KEY"):
        cabeceras["Authorization"] = f"ApiKey {clave}"
    cuerpo = datos if isinstance(datos, str) else json.dumps(datos) if datos is not None else None
    solicitud = Request(url, cuerpo.encode("utf-8") if cuerpo else None, cabeceras, method=metodo)
    with urlopen(solicitud, timeout=timeout) as respuesta:
        contenido = respuesta.read()
        return json.loads(contenido) if contenido.strip() else None


def buscar_elasticsearch(url: str, indice: str, consulta: dict, timeout: int = 30):
    direccion = f"{url.rstrip('/')}/{quote(indice, safe='')}/_search"
    return peticion(direccion, "POST", consulta, timeout=timeout)
