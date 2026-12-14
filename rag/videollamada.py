import atexit
import base64
import binascii
import json
import logging
import os
import re
import signal
import subprocess
import time
import unicodedata
from pathlib import Path
from threading import Lock, Thread
from typing import Annotated, Literal
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StringConstraints

from modelos_embeding.embedder import obtener_embedder
from rag.asr import cargar_asr, liberar_asr, transcribir_wav
from rag.elastic import url_elasticsearch
from rag.imagenes_manual import enlace_manual
from rag.retrieval_chat import (
    MODELO_VISION,
    ampliar_contexto,
    construir_contexto,
    consulta_en_ingles,
    descargar_modelo,
    listar_coches,
    llamar_llm,
    manuales_del_modelo,
    precargar_modelo,
    recuperar_documentos,
)

logger = logging.getLogger("enginex.videollamada")

router = APIRouter(prefix="/videollamada")

MAX_AUDIO_BYTES = 12 * 1024 * 1024
MAX_IMAGEN_BYTES = 6 * 1024 * 1024

_tts_lock = Lock()
_tts_proc: subprocess.Popen | None = None


def _iniciar_tts(esperar: bool = False):
    global _tts_proc
    tts_url = os.getenv("TTS_API_URL", "http://127.0.0.1:8010/v1/tts")
    parsed = urlparse(tts_url)
    health_url = f"{parsed.scheme or 'http'}://{parsed.netloc or '127.0.0.1:8010'}/v1/health"
    with _tts_lock:
        if _tts_proc is None or _tts_proc.poll() is not None:
            try:
                with urlopen(health_url, timeout=0.5) as resp:
                    if resp.status < 300:
                        return
            except (HTTPError, URLError, TimeoutError, OSError):
                pass
            raiz = Path(__file__).resolve().parent.parent
            fish = raiz / "modelos" / "programas" / "fish-speech"
            ckpt = raiz / "modelos" / "tts" / "s2-pro"
            py = fish / ".venv" / "bin" / "python"
            if py.is_file() and ckpt.is_dir():
                _tts_proc = subprocess.Popen(
                    [
                        str(py), "tools/api_server.py",
                        "--listen", f"{parsed.hostname or '127.0.0.1'}:{parsed.port or 8010}",
                        "--llama-checkpoint-path", str(ckpt),
                        "--decoder-checkpoint-path", str(ckpt / "codec.pth"),
                        "--decoder-config-name", "modded_dac_vq",
                    ],
                    cwd=str(fish),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
    if esperar:
        fin = time.monotonic() + 75
        while time.monotonic() < fin:
            try:
                with urlopen(health_url, timeout=1) as resp:
                    if resp.status < 300:
                        return
            except (HTTPError, URLError, TimeoutError, OSError):
                time.sleep(0.5)


def _parar_tts():
    global _tts_proc
    with _tts_lock:
        proc, _tts_proc = _tts_proc, None
    if proc and proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait(timeout=2)


atexit.register(_parar_tts)


class ConsultaVideollamada(BaseModel):
    audio_b64: Annotated[str, StringConstraints(min_length=1, max_length=18_000_000)]
    imagen_b64: Annotated[str, StringConstraints(max_length=9_000_000)] = ""
    marca: Annotated[str, StringConstraints(max_length=80)] = ""
    modelo: Annotated[str, StringConstraints(max_length=80)] = ""
    anio: int | None = Field(default=None, ge=1900, le=2100)
    anterior: Annotated[str, StringConstraints(max_length=1500)] = ""


class CocheDetectado(BaseModel):
    marca: str
    modelo: str
    anio: int


class FuenteVideollamada(BaseModel):
    manual: str
    pagina: int
    url: str | None = None


class RespuestaVideollamada(BaseModel):
    estado: Literal["ok", "sin_audio", "solo_texto"]
    pregunta: str
    respuesta: str
    audio_b64: str = ""
    mime: str = "audio/wav"
    coche: CocheDetectado | None = None
    fuentes: list[FuenteVideollamada] = Field(default_factory=list)


def _decodificar_base64(dato: str, maximo: int, etiqueta: str) -> bytes:
    limpio = dato.split(",", 1)[1] if "," in dato and dato.startswith("data:") else dato
    limpio = "".join(limpio.split())
    if not limpio:
        return b""
    try:
        bruto = base64.b64decode(limpio, validate=True)
    except (binascii.Error, ValueError) as error:
        raise HTTPException(400, f"El campo {etiqueta} no contiene base64 válido.") from error
    if len(bruto) > maximo:
        raise HTTPException(413, f"El campo {etiqueta} supera el tamaño máximo permitido.")
    return bruto


def _normalizar_busqueda(texto: str) -> str:
    sin_tildes = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[\s_-]+", " ", sin_tildes.lower()).strip()


def _limpiar_texto_tts(texto: str) -> str:
    limpio = re.sub(r"[*_`#>\[\]]+", "", texto)
    return re.sub(r"\s+", " ", limpio).strip()


def sintetizar_voz(texto: str, timeout: int = 90) -> bytes:
    """Sintetiza español con el servidor Fish Audio S2-Pro y devuelve bytes WAV."""
    tts_url = os.getenv("TTS_API_URL", "http://127.0.0.1:8010/v1/tts")
    cuerpo = json.dumps({
        "text": _limpiar_texto_tts(texto),
        "format": "wav",
        "normalize": False,
    }).encode("utf-8")
    peticion = Request(
        tts_url,
        data=cuerpo,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(peticion, timeout=timeout) as resp:
        return resp.read()


def _detectar_coche(url: str, indice: str, texto: str) -> tuple[str, str, int | None]:
    texto_norm = _normalizar_busqueda(texto)
    coincidencias = []
    for coche, _ in listar_coches(url, indice):
        mk = _normalizar_busqueda(coche["make"])
        md = _normalizar_busqueda(coche["model"])
        md_sin_marca = md.removeprefix(f"{mk} ").strip()
        patron_modelo = re.escape(md_sin_marca or md)
        if re.search(rf"\b{patron_modelo}\b", texto_norm) and (
            not md_sin_marca or re.search(rf"\b{re.escape(mk)}\b", texto_norm) or len(md_sin_marca) >= 4
        ):
            coincidencias.append((len(md_sin_marca or md), coche))

    if not coincidencias:
        return "", "", None

    coincidencias.sort(key=lambda item: (item[0], item[1]["year"]), reverse=True)
    anios_texto = re.findall(r"\b(19\d\d|20\d\d)\b", texto_norm)
    anio_mencionado = int(anios_texto[-1]) if anios_texto else None
    elegido = coincidencias[0][1]
    marca_res, modelo_res = elegido["make"], elegido["model"]
    anios_disp = {c["year"] for _, c in coincidencias if c["make"] == marca_res and c["model"] == modelo_res}
    anio_res = anio_mencionado if anio_mencionado in anios_disp else max(anios_disp)
    return marca_res, modelo_res, anio_res


def _resolver_coche_y_contexto(pregunta: str, marca: str, modelo: str, anio: int | None, anterior: str):
    url = url_elasticsearch()
    indice = os.getenv("ELASTIC_INDEX", "enginex-manuales")
    modelo_llm = os.getenv("LLAMA_VISION_MODEL_PATH", os.getenv("LLAMA_MODEL_PATH", MODELO_VISION))

    marca_res = marca.strip().lower()
    modelo_res = "-".join(modelo.strip().lower().split())
    anio_res = anio

    if not (marca_res and modelo_res):
        marca_res, modelo_res, anio_det = _detectar_coche(url, indice, f"{anterior} {pregunta}")
        anio_res = anio_res or anio_det

    if not (marca_res and modelo_res):
        return None, "", []

    manuales = manuales_del_modelo(url, indice, marca_res, modelo_res)
    if not manuales:
        return None, "", []

    if anio_res not in manuales:
        anio_res = max(manuales)

    consulta = consulta_en_ingles(pregunta, modelo_llm, anterior)
    embedder = obtener_embedder()
    documentos = []
    for mod in sorted(manuales[anio_res]):
        documentos.extend(
            recuperar_documentos(consulta, marca_res, mod, anio_res, embedder, url, indice, k=4, hibrida=True)
        )
    documentos.sort(key=lambda d: d.get("puntuacion") or 0, reverse=True)
    documentos = ampliar_contexto(documentos[:4], url, indice)
    contexto = construir_contexto(documentos, mostrar_puntuacion=False)
    fuentes = [
        FuenteVideollamada(
            manual=doc["manual"],
            pagina=doc["page"],
            url=enlace_manual(doc["manual"], doc["page"]),
        )
        for doc in documentos
    ]
    return CocheDetectado(marca=marca_res, modelo=modelo_res, anio=anio_res), contexto, fuentes


def _responder_con_vision(
    pregunta: str,
    imagen_b64: str,
    coche: CocheDetectado | None,
    contexto: str,
    anterior: str,
) -> str:
    bloques = [
        "Eres Antonio Lobato hablando en directo con un usuario en una videollamada de Enginex.",
        "Ves en tiempo real una captura de la cámara del usuario y escuchas su pregunta.",
        "Responde en español natural, directo y conversacional, en 2 a 4 frases claras para ser leídas en voz alta.",
        "No uses Markdown, asteriscos, listas con guiones ni enlaces en tu respuesta.",
        "Si hay imagen, ten en cuenta lo que se ve en ella (testigos del cuadro, pieza, coche, persona o entorno) sin inventar detalles que no se distingan.",
    ]
    if coche:
        bloques.append(f"Vehículo de referencia: {coche.marca} {coche.modelo} ({coche.anio}).")
    if contexto:
        bloques.append("Extractos del manual oficial para apoyar tu respuesta:\n" + contexto[:3200])
    if anterior.strip():
        bloques.append(f"Turno anterior del usuario: {anterior.strip()}")
    bloques.append(f"Pregunta hablada del usuario: {pregunta}")

    mensaje = {"role": "user", "content": "\n\n".join(bloques)}
    if imagen_b64:
        mensaje["images"] = [imagen_b64]

    modelo_llm = os.getenv("LLAMA_VISION_MODEL_PATH", os.getenv("LLAMA_MODEL_PATH", MODELO_VISION))
    texto = llamar_llm(modelo_llm, [mensaje], temperature=0.35, num_predict=220).strip()
    return texto or "Perdona, no he podido formular la respuesta ahora mismo. ¿Puedes repetir la pregunta?"


@router.post("/cargar")
def cargar_videollamada():
    Thread(target=_iniciar_tts, daemon=True).start()
    Thread(target=cargar_asr, daemon=True).start()
    Thread(
        target=precargar_modelo,
        args=(os.getenv("LLAMA_VISION_MODEL_PATH", os.getenv("LLAMA_MODEL_PATH", MODELO_VISION)),),
        daemon=True,
    ).start()
    return {"ok": True}


@router.post("/descargar")
def descargar_videollamada():
    _parar_tts()
    liberar_asr()
    descargar_modelo()
    return {"ok": True}


@router.post("/consultar", response_model=RespuestaVideollamada)
def consultar_videollamada(entrada: ConsultaVideollamada):
    wav_bytes = _decodificar_base64(entrada.audio_b64, MAX_AUDIO_BYTES, "audio_b64")
    if not wav_bytes:
        raise HTTPException(400, "El audio está vacío.")

    try:
        pregunta = transcribir_wav(wav_bytes)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    except FileNotFoundError as error:
        raise HTTPException(503, str(error)) from error

    if not pregunta.strip():
        return RespuestaVideollamada(
            estado="sin_audio",
            pregunta="",
            respuesta="No te he escuchado bien, ¿puedes repetir?",
            audio_b64="",
        )

    imagen_bytes = _decodificar_base64(entrada.imagen_b64, MAX_IMAGEN_BYTES, "imagen_b64")
    imagen_limpia = base64.b64encode(imagen_bytes).decode("ascii") if imagen_bytes else ""

    coche = None
    contexto = ""
    fuentes: list[FuenteVideollamada] = []
    try:
        coche, contexto, fuentes = _resolver_coche_y_contexto(
            pregunta, entrada.marca, entrada.modelo, entrada.anio, entrada.anterior
        )
    except (URLError, HTTPError, TimeoutError, OSError, ValueError, KeyError, IndexError) as error:
        logger.warning("RAG opcional omitido en videollamada: %s", error)

    try:
        respuesta = _responder_con_vision(pregunta, imagen_limpia, coche, contexto, entrada.anterior)
    except (OSError, TimeoutError, ValueError, KeyError, IndexError) as error:
        raise HTTPException(502, "El asistente visual no pudo responder en este momento.") from error

    try:
        _iniciar_tts(esperar=True)
        wav_tts = sintetizar_voz(respuesta)
    except (URLError, HTTPError, TimeoutError, OSError) as error:
        logger.warning("TTS no disponible en videollamada: %s", error)
        return RespuestaVideollamada(
            estado="solo_texto",
            pregunta=pregunta,
            respuesta=respuesta,
            audio_b64="",
            coche=coche,
            fuentes=fuentes,
        )

    return RespuestaVideollamada(
        estado="ok",
        pregunta=pregunta,
        respuesta=respuesta,
        audio_b64=base64.b64encode(wav_tts).decode("ascii"),
        coche=coche,
        fuentes=fuentes,
    )
