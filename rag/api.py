import base64
import hmac
import io
import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from queue import Queue
from threading import Lock, Thread
from typing import Annotated, Literal
from urllib.error import HTTPError, URLError
from urllib.parse import quote

from fastapi import FastAPI, Header, HTTPException, Query, Response
from fastapi.responses import FileResponse, StreamingResponse
from PIL import Image
from pydantic import BaseModel, Field, StringConstraints

from modelos_embeding.embedder import embedder_cargado, liberar_embedder, obtener_embedder
from rag.catalogo import consultar_catalogo
from rag.conversaciones import router as conversaciones
from rag.elastic import peticion, url_elasticsearch, url_indice
from rag.imagenes_manual import (
    archivo_manual,
    enlace_manual,
    imagenes_de_pagina,
    raiz_imagenes,
    raiz_manuales,
)
from rag.asistente import (
    ampliar_contexto,
    consulta_en_ingles,
    descargar_modelo,
    ejecutar_agente_busqueda,
    interpretar_coche,
    listar_coches,
    llama_activo,
    llama_pid,
    manuales_del_modelo,
    pausar_benchmark,
    precargar_modelo,
    reanudar_benchmark,
    recuperar_documentos,
    responder_con_fuentes,
)
from rag.infra.config import MODELO_LOCAL
from rag.videollamada import router as videollamada

app = FastAPI(title="Antonio Lobato")
app.include_router(conversaciones)
app.include_router(videollamada)

Texto = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class Pregunta(BaseModel):
    pregunta: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    marca: Texto
    modelo: Texto
    anio: int | None = Field(default=None, ge=1900, le=2100)
    agente: bool = False


class PreguntaChat(Pregunta):
    anterior: Annotated[str, StringConstraints(max_length=1000)] = ""


class ElegirAnio(BaseModel):
    estado: Literal["elegir_anio"] = "elegir_anio"
    anios: list[int]


class Fuente(BaseModel):
    numero: int | None = None
    citada: bool = False
    manual: str
    pagina: int
    url: str | None = None
    fragmento: str = ""
    puntuacion: float | None = None
    imagenes: list[str] = Field(default_factory=list)


class Respuesta(Pregunta):
    respuesta: str
    fuentes: list[Fuente]
    recuperados: list[Fuente] = Field(default_factory=list)
    traza: list[dict] = Field(default_factory=list)
    manual_url: str | None = None
    estado: Literal["respondida", "sin_evidencia", "sin_manual"]
    tiempo_respuesta_ms: float | None = None
    fecha: datetime


class EntradaHistorial(Respuesta):
    id: str


def url_historial():
    return url_indice(os.getenv("ELASTIC_HISTORY_INDEX", "enginex-historial"))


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


@app.get("/manuales/{marca}/{nombre}", include_in_schema=False)
def abrir_manual(marca: str, nombre: str):
    archivo = archivo_manual(f"{marca}/{nombre}")
    if archivo is None:
        raise HTTPException(404, "Ese manual no está disponible.")
    return FileResponse(archivo, media_type="application/pdf")


@app.get("/chat/anios", response_model=list[int])
def anios_chat(marca: Texto, modelo: Texto):
    try:
        manuales = manuales_del_modelo(
            url_elasticsearch(),
            os.getenv("ELASTIC_INDEX", "enginex-manuales"),
            marca.lower(),
            "-".join(modelo.lower().split()),
        )
    except (URLError, TimeoutError) as error:
        raise HTTPException(503, "No se pudo consultar el índice de manuales.") from error
    return sorted(manuales, reverse=True)


def _codificar_imagen_b64(ruta_rel: str) -> str:
    archivo = raiz_imagenes() / ruta_rel
    with Image.open(archivo) as foto:
        if foto.mode in ("RGBA", "LA", "P"):
            fondo = Image.new("RGB", foto.size, (255, 255, 255))
            fondo.paste(foto.convert("RGBA"), mask=foto.convert("RGBA").split()[-1])
            foto = fondo
        elif foto.mode != "RGB":
            foto = foto.convert("RGB")
        foto.thumbnail((1024, 1024))
        buf = io.BytesIO()
        foto.save(buf, format="JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _preparar_imagenes(documentos: list[dict], limite: int = 4) -> list[dict]:
    markdown = raiz_manuales().parent / "markdown"
    imagenes_dir = raiz_imagenes()
    vistas: set[str] = set()
    resultado: list[dict] = []
    for doc in documentos:
        for ruta in imagenes_de_pagina(doc["manual"], doc["page"], markdown, imagenes_dir):
            if ruta in vistas:
                continue
            vistas.add(ruta)
            try:
                b64 = _codificar_imagen_b64(ruta)
            except OSError:
                continue
            resultado.append({
                "id": f"IMG_{len(resultado) + 1}",
                "url": f"/imagenes/{quote(ruta)}",
                "b64": b64,
                "pagina": doc["page"],
            })
            if len(resultado) >= limite:
                return resultado
    return resultado


def resolver_pregunta(datos: Pregunta, *, castellano=False, anterior="", avisar=lambda fase: None) -> Respuesta | ElegirAnio:
    t_inicio = time.monotonic()
    marca = datos.marca.lower().removesuffix(f" {datos.modelo.lower()}")
    modelo = "-".join(datos.modelo.lower().split()).removeprefix(f"{marca}-") or "-".join(datos.modelo.lower().split())
    url = url_elasticsearch()
    indice = os.getenv("ELASTIC_INDEX", "enginex-manuales")
    modelo_local = os.getenv("LLAMA_MODEL_PATH", MODELO_LOCAL)
    consulta = datos.pregunta
    buscando_manual = {
        "fase": "buscando",
        "detalle": f"Buscando información del {datos.marca} {datos.modelo}",
    }

    try:
        anio = datos.anio
        hay_manual = True
        if anio is None or any(c.isdigit() for c in modelo):
            avisar(buscando_manual)
            manuales = manuales_del_modelo(url, indice, marca, modelo)
            if anio is None and len(manuales) > 1:
                return ElegirAnio(anios=sorted(manuales, reverse=True))
            if anio is None and manuales:
                anio = next(iter(manuales))
            hay_manual = anio in manuales
            coincidencias = manuales.get(anio, set())
            if modelo not in coincidencias and len(coincidencias) == 1:
                modelo = coincidencias.pop()

        documentos = []
        traza: list[dict] = []
        if anio is not None and hay_manual:
            if castellano:
                try:
                    avisar({
                        "fase": "pensando",
                        "detalle": "Pensando",
                        "pensamiento": f"Interpretando consulta: «{datos.pregunta[:110]}»",
                    })
                    consulta = consulta_en_ingles(datos.pregunta, modelo_local, anterior)
                except (OSError, TimeoutError, ValueError, KeyError, IndexError) as error:
                    logging.getLogger(__name__).warning(
                        "Traducción fallida (%s); búsqueda con la consulta original", type(error).__name__
                    )
            avisar(buscando_manual)
            if datos.agente:
                documentos, traza, _ = ejecutar_agente_busqueda(
                    consulta, obtener_embedder(), url, indice,
                    modelo_llm=modelo_local, marca=marca, modelo=modelo, anio=anio,
                )
            else:
                documentos = recuperar_documentos(
                    consulta, marca, modelo, anio, obtener_embedder(), url, indice,
                )
            documentos = ampliar_contexto(documentos, url, indice)
            if documentos:
                paginas = sorted({int(d["page"]) for d in documentos if d.get("page") is not None})
                if paginas:
                    rango = f"{paginas[0]}-{paginas[-1]}" if len(paginas) > 1 else str(paginas[0])
                    avisar({
                        "fase": "buscando",
                        "detalle": f"Leyendo páginas {rango}",
                    })
    except (URLError, TimeoutError) as error:
        raise HTTPException(503, "No se pudo consultar el índice de manuales.") from error

    imagenes_disp = _preparar_imagenes(documentos) if documentos else []
    try:
        if documentos:
            extracto = " ".join((documentos[0].get("text") or "").split())[:130]
            avisar({
                "fase": "escribiendo",
                "detalle": "Pensando",
                "pensamiento": f"{extracto}…" if extracto else "",
            })
        try:
            texto, fuentes = responder_con_fuentes(
                consulta, documentos, modelo_local, castellano=castellano, imagenes=imagenes_disp,
            )
        except (OSError, TimeoutError, ValueError, KeyError, IndexError) as error:
            if not imagenes_disp:
                raise
            logging.getLogger(__name__).warning(
                "Generación con imágenes fallida (%s); reintento con texto", type(error).__name__
            )
            texto, fuentes = responder_con_fuentes(
                consulta, documentos, modelo_local, castellano=castellano,
            )
    except (OSError, TimeoutError, ValueError, KeyError, IndexError) as error:
        logging.getLogger(__name__).warning("Generación fallida (%s)", type(error).__name__)
        raise HTTPException(503, "No se pudo consultar el modelo local.") from error

    en_texto = set(re.findall(r"\[\[IMG:([^\]]+)\]\]", texto))
    numeros = {(doc["manual"], doc["page"]): numero
               for numero, doc in enumerate(documentos, 1)}
    citadas = {(fuente["manual"], fuente["pagina"]) for fuente in fuentes}
    recuperados = [
        Fuente(
            numero=numero, citada=(doc["manual"], doc["page"]) in citadas,
            manual=doc["manual"], pagina=doc["page"],
            url=enlace_manual(doc["manual"], doc["page"]),
            fragmento=(doc.get("text") or "")[:3600],
            puntuacion=doc.get("puntuacion"),
        )
        for numero, doc in enumerate(documentos, 1)
    ]
    numeros_validos = {n for clave, n in numeros.items() if clave in citadas}
    texto = re.sub(r"\[F(\d+)\]", lambda m: m[0] if int(m[1]) in numeros_validos else "", texto)
    for fuente in fuentes:
        numero = numeros[(fuente["manual"], fuente["pagina"])]
        fuente.update(recuperados[numero - 1].model_dump())
        fuente["imagenes"] = [
            url_img
            for ruta in imagenes_de_pagina(
                fuente["manual"], fuente["pagina"], raiz_manuales().parent / "markdown", raiz_imagenes(),
            )
            if (url_img := f"/imagenes/{quote(ruta)}") not in en_texto
        ]

    estado = "respondida" if fuentes else "sin_evidencia" if documentos else "sin_manual"
    if castellano and estado == "sin_evidencia":
        texto = "No encontré una respuesta en las páginas consultadas del manual."
    elif castellano and estado == "sin_manual":
        texto = "No encontré un manual para ese coche y año."

    return Respuesta(
        **datos.model_dump(exclude={"anio"}),
        anio=anio,
        respuesta=texto,
        fuentes=fuentes,
        recuperados=recuperados,
        traza=traza,
        estado=estado,
        manual_url=enlace_manual(documentos[0]["manual"]) if estado == "sin_evidencia" else None,
        tiempo_respuesta_ms=round((time.monotonic() - t_inicio) * 1000, 2),
        fecha=datetime.now(timezone.utc),
    )


TIMEOUT_INACTIVIDAD_S = 120.0
_ping_lock = Lock()
_ultimo_ping = 0.0
_cargando_modelo = False
_vigilante_iniciado = False


def _vigilar_inactividad():
    global _ultimo_ping
    while True:
        time.sleep(10)
        with _ping_lock:
            ultimo = _ultimo_ping
            cargando = _cargando_modelo
        if not ultimo or cargando:
            continue
        if time.monotonic() - ultimo >= TIMEOUT_INACTIVIDAD_S:
            modelo = os.getenv("LLAMA_MODEL_PATH", MODELO_LOCAL)
            if llama_pid() is not None or embedder_cargado() or llama_activo(modelo=modelo):
                liberar_embedder()
                descargar_modelo()
            else:
                reanudar_benchmark()
            with _ping_lock:
                if _ultimo_ping == ultimo:
                    _ultimo_ping = 0.0


def _registrar_actividad():
    global _ultimo_ping, _vigilante_iniciado
    with _ping_lock:
        _ultimo_ping = time.monotonic()
        if not _vigilante_iniciado:
            _vigilante_iniciado = True
            Thread(target=_vigilar_inactividad, daemon=True).start()


def _asegurar_modelo_cargado():
    global _cargando_modelo
    modelo = os.getenv("LLAMA_MODEL_PATH", MODELO_LOCAL)
    if embedder_cargado() and llama_activo(modelo=modelo):
        pausar_benchmark(modelo, esperar=False)
        return
    with _ping_lock:
        if _cargando_modelo:
            return
        _cargando_modelo = True

    def _cargar():
        global _cargando_modelo
        try:
            pausar_benchmark(modelo, esperar=False)
            obtener_embedder()
            try:
                precargar_modelo(modelo)
            except (OSError, TimeoutError, RuntimeError):
                pass
        finally:
            with _ping_lock:
                _cargando_modelo = False

    Thread(target=_cargar, daemon=True).start()


@app.post("/chat/ping")
def ping_chat():
    _registrar_actividad()
    _asegurar_modelo_cargado()
    modelo = os.getenv("LLAMA_MODEL_PATH", MODELO_LOCAL)
    cargado = embedder_cargado() and llama_activo(modelo=modelo) and (not _cargando_modelo)
    return {"ok": True, "cargado": cargado, "cargando": _cargando_modelo}


@app.post("/chat/cargar")
def cargar_modelos_chat():
    _registrar_actividad()
    _asegurar_modelo_cargado()
    return {"ok": True}


@app.post("/chat/descargar")
def descargar_modelos_chat():
    liberar_embedder()
    descargar_modelo()
    return {"ok": True}


class MensajeHistorial(BaseModel):
    rol: Literal["usuario", "asistente"]
    texto: Annotated[str, StringConstraints(max_length=1000)] = ""


class InterpretarEntrada(BaseModel):
    mensaje: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    marca: Annotated[str, StringConstraints(max_length=80)] = ""
    modelo: Annotated[str, StringConstraints(max_length=80)] = ""
    anio: int | None = Field(default=None, ge=1900, le=2100)
    pendiente: Annotated[str, StringConstraints(max_length=1000)] = ""
    historial: list[MensajeHistorial] = Field(default_factory=list, max_length=10)


class InterpretarSalida(BaseModel):
    marca: str
    modelo: str
    anio: int | None = None
    sin_anio: bool = False
    es_pregunta: bool = False
    es_catalogo: bool = False
    respuesta: str = ""
    coches: list[dict] = Field(default_factory=list)


_catalogo_modelos_cache: dict[str, list[str]] | None = None


def _catalogo_modelos() -> dict[str, list[str]]:
    global _catalogo_modelos_cache
    if _catalogo_modelos_cache is None:
        por_marca: dict[str, set[str]] = {}
        for c, _ in listar_coches(url_elasticsearch(), os.getenv("ELASTIC_INDEX", "enginex-manuales")):
            por_marca.setdefault(c["make"], set()).add(c["model"])
        _catalogo_modelos_cache = {m: sorted(mods) for m, mods in sorted(por_marca.items())}
    return _catalogo_modelos_cache


def _consulta_con_vehiculo_explicito(mensaje: str, catalogo: dict[str, list[str]]) -> dict | None:
    """Resuelve preguntas con un único vehículo escrito de forma inequívoca."""
    texto = mensaje.casefold()
    if not re.match(r"^\s*¿?\s*(?:qué|que|cómo|como|cuál|cual|dónde|donde|cuánto|cuanto|what|how|where)\b", texto):
        return None
    if re.search(r"\b(?:compar\w*|versus|vs|catálogo|catalogo|listar|ranking|top)\b", texto):
        return None
    coincidencias = set()
    for marca, modelos in catalogo.items():
        for modelo in modelos:
            nombre = r"[-\s]*".join(re.escape(p) for p in re.split(r"[-\s]+", modelo.casefold()))
            patron = rf"(?<!\w){re.escape(marca.casefold())}\s+{nombre}\s+(?:(?:de|del)\s+)?(19\d{{2}}|20\d{{2}}|2100)(?!\w)"
            for resultado in re.finditer(patron, texto):
                coincidencias.add((marca, modelo, int(resultado[1])))
    if len(coincidencias) != 1:
        return None
    marca, modelo, anio = coincidencias.pop()
    return {"marca": marca, "modelo": modelo, "anio": anio, "es_pregunta": True}


@app.post("/chat/interpretar", response_model=InterpretarSalida)
def interpretar_chat(datos: InterpretarEntrada):
    _registrar_actividad()
    modelo_local = os.getenv("LLAMA_MODEL_PATH", MODELO_LOCAL)
    try:
        cat = _catalogo_modelos()
    except (URLError, TimeoutError) as error:
        raise HTTPException(503, "No se pudo consultar el índice de manuales.") from error

    vehiculo = _consulta_con_vehiculo_explicito(datos.mensaje, cat)
    if vehiculo is not None:
        _asegurar_modelo_cargado()
        return InterpretarSalida(**vehiculo)

    try:
        res = interpretar_coche(
            datos.mensaje,
            datos.marca,
            datos.modelo,
            datos.anio,
            cat,
            modelo_local,
            pendiente=datos.pendiente,
            historial=[m.model_dump() for m in datos.historial],
        )
    except (OSError, ValueError, KeyError, IndexError) as error:
        raise HTTPException(503, "No se pudo interpretar el vehículo con el modelo local.") from error

    if res.get("es_catalogo"):
        try:
            manuales = raiz_manuales()
            catalogo_res = consultar_catalogo(
                manuales.parent / "csv",
                manuales,
                datos.mensaje,
                res.get("marca_catalogo", ""),
            )
            res["coches"] = catalogo_res.get("coches", [])
        except (URLError, TimeoutError, OSError) as error:
            raise HTTPException(503, "No se pudo consultar el índice de manuales.") from error
    return InterpretarSalida(**res)


def _registrar_consulta_historial(respuesta: Respuesta) -> None:
    """Guarda la consulta individual en `enginex-historial` para análisis en Kibana."""
    try:
        peticion(f"{url_historial()}/_doc", "POST", respuesta.model_dump(mode="json", exclude={"recuperados"}), timeout=5)
    except (URLError, OSError, ValueError) as error:
        logging.getLogger(__name__).warning(
            "No se pudo guardar una pregunta de EngineX en Elasticsearch (%s)", error
        )


@app.post("/chat/respuesta", response_model=Respuesta | ElegirAnio)
def responder_chat(datos: PreguntaChat):
    return _responder_chat(datos)


def _responder_chat(datos, **opciones):
    _registrar_actividad()
    pausar_benchmark(os.getenv("LLAMA_MODEL_PATH", MODELO_LOCAL), esperar=False)
    resultado = resolver_pregunta(datos, castellano=True, anterior=datos.anterior, **opciones)
    if isinstance(resultado, Respuesta):
        _registrar_consulta_historial(resultado)
    return resultado


@app.post("/chat/respuesta/progreso")
def responder_chat_progreso(datos: PreguntaChat):
    eventos = Queue()

    def responder():
        def emitir_fase(fase):
            eventos.put(fase if isinstance(fase, dict) else {"fase": fase})

        try:
            resultado = _responder_chat(datos, avisar=emitir_fase)
            eventos.put({"resultado": resultado.model_dump(mode="json")})
        except HTTPException as error:
            eventos.put({"error": error.detail})
        except Exception:
            logging.getLogger(__name__).exception("Error al responder al chat")
            eventos.put({"error": "No se pudo completar la consulta."})
        finally:
            eventos.put(None)

    def emitir():
        Thread(target=responder, daemon=True).start()
        for evento in iter(eventos.get, None):
            yield json.dumps(evento, ensure_ascii=False) + "\n"

    return StreamingResponse(emitir(), media_type="application/x-ndjson")


@app.post("/chat/agente", response_model=Respuesta | ElegirAnio)
def responder_chat_agente(datos: PreguntaChat):
    """Responde usando el bucle agéntico sobre Elasticsearch y devuelve la traza de herramientas."""
    _registrar_actividad()
    resultado = resolver_pregunta(datos.model_copy(update={"agente": True}), castellano=True, anterior=datos.anterior)
    if isinstance(resultado, Respuesta):
        _registrar_consulta_historial(resultado)
    return resultado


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
        guardado = peticion(f"{url_historial()}/_doc?refresh=wait_for", "POST", respuesta.model_dump(mode="json", exclude={"recuperados"}))
    except (URLError, TimeoutError) as error:
        raise HTTPException(503, "No se pudo guardar la consulta en el historial.") from error
    return EntradaHistorial(id=guardado["_id"], **respuesta.model_dump())


@app.get("/historial", response_model=list[EntradaHistorial])
def consultar_historial(
    limite: Annotated[int, Query(ge=1, le=100)] = 20,
    authorization: Annotated[str | None, Header()] = None,
):
    token = os.getenv("ENGINEX_HISTORY_ADMIN_TOKEN", "")
    if not token:
        raise HTTPException(404, "El historial administrativo está desactivado.")
    recibido = (authorization or "").encode("utf-8")
    if not hmac.compare_digest(recibido, ("Bearer " + token).encode("utf-8")):
        raise HTTPException(403, "Acceso al historial no autorizado.")
    try:
        datos = peticion(f"{url_historial()}/_search", "POST", {
            "size": limite,
            "sort": [{"fecha": {"order": "desc", "unmapped_type": "date"}}],
        })
    except HTTPError as error:
        if error.code == 404:
            return []
        raise HTTPException(503, "No se pudo leer el historial.") from error
    except (URLError, TimeoutError) as error:
        raise HTTPException(503, "No se pudo conectar al historial.") from error
    return [EntradaHistorial(id=item["_id"], **item["_source"]) for item in datos["hits"]["hits"]]
