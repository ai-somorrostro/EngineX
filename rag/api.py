import os
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Annotated, Literal
from urllib.error import HTTPError, URLError
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.responses import FileResponse
from ollama import ResponseError
from pydantic import BaseModel, Field, StringConstraints

from rag.catalogo import consultar_catalogo
from rag.conversaciones import router as conversaciones
from rag.imagenes_manual import imagenes_de_pagina

from embeddings.embedder import LocalEmbedder
from rag.retrieval_chat import MODELO_LOCAL
from rag.indexar_manuales import peticion
from rag.retrieval_chat import (
    ampliar_contexto,
    consulta_en_ingles,
    listar_coches,
    recuperar_documentos,
    responder_con_fuentes,
)

app = FastAPI(title="Antonio Lobato")
app.include_router(conversaciones)
_embedder = None
_lock = Lock()

Texto = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class Pregunta(BaseModel):
    pregunta: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    marca: Texto
    modelo: Texto
    anio: int | None = Field(default=None, ge=1900, le=2100)


class PreguntaChat(Pregunta):
    anterior: Annotated[str, StringConstraints(max_length=1000)] = ""


class ElegirAnio(BaseModel):
    estado: Literal["elegir_anio"] = "elegir_anio"
    anios: list[int]


class Fuente(BaseModel):
    manual: str
    pagina: int
    url: str | None = None
    imagenes: list[str] = Field(default_factory=list)


class Respuesta(Pregunta):
    respuesta: str
    fuentes: list[Fuente]
    manual_url: str | None = None
    estado: Literal["respondida", "sin_evidencia", "sin_manual"]
    fecha: datetime


class EntradaHistorial(Respuesta):
    id: str


def obtener_embedder():
    global _embedder
    with _lock:
        if _embedder is None:
            _embedder = LocalEmbedder()
    return _embedder


def url_elasticsearch():
    return os.getenv("ELASTIC_URL", "http://127.0.0.1:9201").rstrip("/")


def url_historial():
    indice = os.getenv("ELASTIC_HISTORY_INDEX", "enginex-historial")
    return f"{url_elasticsearch()}/{quote(indice, safe='')}"


def raiz_manuales():
    return Path(os.getenv("MANUALES_DIR", Path(__file__).resolve().parent.parent / "data/docs")).resolve()


def raiz_imagenes():
    return (raiz_manuales().parent / "images").resolve()


@app.get("/catalogo")
def catalogo(pregunta: Annotated[str, Query(max_length=1000)] = "", marca: Annotated[str, Query(max_length=80)] = ""):
    manuales = raiz_manuales()
    return consultar_catalogo(manuales.parent / "csv", manuales, pregunta, marca)


@app.get("/imagenes/{marca}/{modelo}/{nombre}", include_in_schema=False)
def abrir_imagen(marca: str, modelo: str, nombre: str):
    raiz = raiz_imagenes()
    ruta = (raiz / marca / modelo / nombre).resolve()
    if not ruta.is_relative_to(raiz) or ruta.suffix.lower() != ".png" or not ruta.is_file():
        raise HTTPException(404, "Esa imagen no está disponible.")
    return FileResponse(ruta, media_type="image/png")


def archivo_manual(ruta):
    raiz = raiz_manuales()
    ruta = Path(ruta)
    if len(ruta.parts) != 2 or ruta.suffix.lower() != ".pdf":
        return None
    archivo = (raiz / ruta).resolve()
    if archivo.is_relative_to(raiz) and archivo.is_file():
        return archivo
    return None


def enlace_manual(manual, pagina=None):
    ruta = Path(manual).with_suffix(".pdf")
    if archivo_manual(ruta):
        url = f"/manuales/{quote(ruta.as_posix())}"
        return f"{url}#page={pagina}" if pagina is not None else url
    return None


@app.get("/manuales/{marca}/{nombre}", include_in_schema=False)
def abrir_manual(marca: str, nombre: str):
    archivo = archivo_manual(f"{marca}/{nombre}")
    if archivo is None:
        raise HTTPException(404, "Ese manual no está disponible.")
    return FileResponse(archivo, media_type="application/pdf")


def manuales_del_modelo(url, indice, marca, modelo):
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


@app.get("/chat/anios", response_model=list[int])
def anios_chat(marca: Texto, modelo: Texto):
    try:
        manuales = manuales_del_modelo(
            url_elasticsearch(), os.getenv("ELASTIC_INDEX", "enginex-manuales"),
            marca.lower(), "-".join(modelo.lower().split()),
        )
    except (URLError, TimeoutError) as error:
        raise HTTPException(503, "No se pudo consultar el índice de manuales.") from error
    return sorted(manuales, reverse=True)


def resolver_pregunta(datos: Pregunta, *, castellano=False, anterior="") -> Respuesta | ElegirAnio:
    modelo = "-".join(datos.modelo.lower().split())
    marca = datos.marca.lower().removesuffix(f" {datos.modelo.lower()}")
    url = url_elasticsearch()
    indice = os.getenv("ELASTIC_INDEX", "enginex-manuales")
    modelo_local = os.getenv("OLLAMA_MODEL", MODELO_LOCAL)
    consulta = datos.pregunta
    try:
        anio = datos.anio
        if anio is None or any(c.isdigit() for c in modelo):
            manuales = manuales_del_modelo(url, indice, marca, modelo)
            if anio is None and len(manuales) > 1:
                return ElegirAnio(anios=sorted(manuales, reverse=True))
            if anio is None and manuales:
                anio = next(iter(manuales))
            coincidencias = manuales.get(anio, set())
            if modelo not in coincidencias and len(coincidencias) == 1:
                modelo = coincidencias.pop()

        documentos = []
        if anio is not None:
            if castellano:
                try:
                    consulta = consulta_en_ingles(datos.pregunta, modelo_local, anterior)
                except (ResponseError, OSError, TimeoutError, ValueError, KeyError) as error:
                    raise HTTPException(503, "No se pudo preparar la búsqueda en inglés.") from error
            documentos = recuperar_documentos(
                consulta, marca, modelo, anio, obtener_embedder(), url, indice,
            )
            documentos = ampliar_contexto(documentos, url, indice)
    except (URLError, TimeoutError) as error:
        raise HTTPException(503, "No se pudo consultar el índice de manuales.") from error

    try:
        texto, fuentes = responder_con_fuentes(
            consulta, documentos, modelo_local, castellano=castellano,
        )
    except (ResponseError, OSError, TimeoutError, ValueError) as error:
        raise HTTPException(503, "No se pudo consultar el modelo local.") from error
    for fuente in fuentes:
        fuente["url"] = enlace_manual(fuente["manual"], fuente["pagina"])
        fuente["imagenes"] = [
            f"/imagenes/{quote(ruta)}"
            for ruta in imagenes_de_pagina(
                fuente["manual"], fuente["pagina"], raiz_manuales().parent / "markdown", raiz_imagenes(),
            )
        ]
    estado = "respondida" if fuentes else "sin_evidencia" if documentos else "sin_manual"
    if castellano and estado == "sin_evidencia":
        texto = "No encontré una respuesta en las páginas consultadas del manual."
    elif castellano and estado == "sin_manual":
        texto = "No encontré un manual para ese coche y año."
    return Respuesta(
        **datos.model_dump(exclude={"anio"}), anio=anio,
        respuesta=texto, fuentes=fuentes, estado=estado,
        manual_url=enlace_manual(documentos[0]["manual"]) if estado == "sin_evidencia" else None,
        fecha=datetime.now(timezone.utc),
    )


@app.post("/chat/respuesta", response_model=Respuesta | ElegirAnio)
def responder_chat(datos: PreguntaChat):
    return resolver_pregunta(datos, castellano=True, anterior=datos.anterior)


@app.post(
    "/preguntas", response_model=EntradaHistorial | ElegirAnio, status_code=201,
    responses={200: {"model": ElegirAnio}},
)
def preguntar(datos: Pregunta, respuesta_http: Response):
    respuesta = resolver_pregunta(datos)
    if isinstance(respuesta, ElegirAnio):
        respuesta_http.status_code = 200
        return respuesta
    try:
        guardado = peticion(f"{url_historial()}/_doc?refresh=wait_for", "POST", respuesta.model_dump(mode="json"))
    except (URLError, TimeoutError) as error:
        raise HTTPException(503, "No se pudo guardar la consulta en el historial.") from error
    return EntradaHistorial(id=guardado["_id"], **respuesta.model_dump())


@app.get("/historial", response_model=list[EntradaHistorial])
def consultar_historial(limite: Annotated[int, Query(ge=1, le=100)] = 20):
    try:
        datos = peticion(f"{url_historial()}/_search", "POST", {
            "size": limite, "sort": [{"fecha": "desc"}],
        })
    except HTTPError as error:
        if error.code == 404:
            return []
        raise HTTPException(503, "No se pudo leer el historial.") from error
    except (URLError, TimeoutError) as error:
        raise HTTPException(503, "No se pudo conectar al historial.") from error
    return [EntradaHistorial(id=item["_id"], **item["_source"]) for item in datos["hits"]["hits"]]

@app.get("/chat.js", include_in_schema=False)
def javascript_chat():
    return FileResponse(Path(__file__).with_name("web") / "chat.js", media_type="text/javascript")


@app.get("/", include_in_schema=False)
def interfaz():
    return FileResponse(Path(__file__).with_name("web") / "index.html", media_type="text/html")
