"""Utilidades HTTP ligeras para comunicarse con Elasticsearch sin dependencias pesadas."""

from base64 import b64encode
import json
import os
import ssl
from functools import lru_cache
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

_nodo_activo: str | None = None


def urls_elasticsearch() -> list[str]:
    crudo = os.getenv("ELASTIC_URLS") or os.getenv("ELASTIC_URL") or "http://127.0.0.1:9201"
    urls: list[str] = []
    for parte in crudo.split(","):
        limpia = parte.strip().rstrip("/")
        if limpia and limpia not in urls:
            urls.append(limpia)
    return urls or ["http://127.0.0.1:9201"]


def url_elasticsearch() -> str:
    urls = urls_elasticsearch()
    if _nodo_activo in urls:
        return _nodo_activo
    return urls[0]


def url_indice(indice: str) -> str:
    return f"{url_elasticsearch()}/{quote(indice, safe='')}"


def _candidatos_url(url: str) -> list[tuple[str | None, str]]:
    urls = urls_elasticsearch()
    coincidente = next(
        (u for u in urls if url == u or url.startswith(f"{u}/") or url.startswith(f"{u}?")),
        None,
    )
    if coincidente is None:
        return [(None, url)]

    sufijo = url[len(coincidente):]
    ordenados = ([_nodo_activo] if _nodo_activo in urls else []) + [
        u for u in urls if u != _nodo_activo
    ]
    return [(u, f"{u}{sufijo}") for u in ordenados]


@lru_cache(maxsize=4)
def _contexto_tls(ca: str) -> ssl.SSLContext:
    return ssl.create_default_context(cafile=ca)


def _ejecutar_peticion(url: str, metodo: str, datos, timeout: int, variable_api_key: str):
    formato = "application/x-ndjson" if isinstance(datos, str) else "application/json"
    cabeceras = {"Content-Type": formato}
    opciones = {}
    if url.startswith("https://"):
        if ca := os.getenv("ELASTIC_CA_CERT"):
            opciones["context"] = _contexto_tls(ca)
        if clave := os.getenv(variable_api_key):
            if ":" in clave:
                clave = b64encode(clave.encode()).decode("ascii")
            cabeceras["Authorization"] = f"ApiKey {clave}"
    cuerpo = datos if isinstance(datos, str) else json.dumps(datos) if datos is not None else None
    solicitud = Request(url, cuerpo.encode("utf-8") if cuerpo else None, cabeceras, method=metodo)
    with urlopen(solicitud, timeout=timeout, **opciones) as respuesta:
        contenido = respuesta.read()
        return json.loads(contenido) if contenido.strip() else None


def peticion(url: str, metodo: str = "GET", datos=None, timeout: int = 60, *,
             variable_api_key: str = "ELASTIC_API_KEY"):
    global _nodo_activo
    candidatos = _candidatos_url(url)
    for idx, (base, destino) in enumerate(candidatos):
        es_ultimo = idx == len(candidatos) - 1
        try:
            resultado = _ejecutar_peticion(destino, metodo, datos, timeout, variable_api_key)
            if base is not None:
                _nodo_activo = base
            return resultado
        except HTTPError as error:
            if error.code in (502, 503, 504) and not es_ultimo:
                continue
            raise
        except (URLError, TimeoutError, OSError):
            if not es_ultimo:
                continue
            raise


def buscar_elasticsearch(url: str, indice: str, consulta: dict, timeout: int = 30):
    direccion = f"{url.rstrip('/')}/{quote(indice, safe='')}/_search"
    return peticion(direccion, "POST", consulta, timeout=timeout)
