import os
from datetime import datetime, timezone
from hashlib import sha256
from typing import Annotated, Literal
from urllib.error import HTTPError, URLError
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Response
from pydantic import BaseModel, Field, StringConstraints

from rag.elastic import peticion, url_indice

router = APIRouter(prefix="/conversaciones")
Sesion = Annotated[UUID, Header(alias="X-Chat-Session")]
Texto = Annotated[str, StringConstraints(max_length=4000)]


class Vehiculo(BaseModel):
    marca: Texto = ""
    modelo: Texto = ""
    anio: int | None = Field(default=None, ge=1900, le=2100)


class Cita(BaseModel):
    numero: int | None = None
    citada: bool = False
    manual: Texto
    pagina: int
    url: str | None = None
    fragmento: Texto = ""
    puntuacion: float | None = None
    imagenes: list[str] = Field(default_factory=list, max_length=3)


class ModeloCatalogo(BaseModel):
    marca: Texto
    modelo: Texto
    potencia: float | None = None


class Mensaje(BaseModel):
    rol: Literal["usuario", "asistente"]
    texto: Texto
    fuentes: list[Cita] = Field(default_factory=list, max_length=10)
    recuperados: list[Cita] = Field(default_factory=list, max_length=30)
    manual_url: str | None = None
    anios: list[int] = Field(default_factory=list, max_length=201)
    coches: list[ModeloCatalogo] = Field(default_factory=list, max_length=500)


class Chat(BaseModel):
    titulo: Annotated[str, StringConstraints(max_length=80)] = ""
    mensajes: list[Mensaje] = Field(max_length=300)
    coche: Vehiculo = Field(default_factory=Vehiculo)
    pendiente: Texto = ""
    eligiendo: bool = False
    anterior: Texto = ""
    ultima: Texto = ""
    contexto_ultima: Texto = ""
    revision: int = Field(default=0, ge=0)


def indice():
    historial = os.getenv("ELASTIC_HISTORY_INDEX", "enginex-historial")
    return url_indice(f"{historial}-chats")


def huella(sesion):
    return sha256(sesion.bytes).hexdigest()


def documento(sesion, chat_id):
    return f"{indice()}/_doc/{huella(sesion)}-{chat_id}"


def elastic(url, metodo, datos=None):
    try:
        return peticion(url, metodo, datos)
    except HTTPError as error:
        if error.code == 404:
            return None
        if error.code == 409:
            raise HTTPException(409, "El chat cambió en otra pestaña. Vuelve a abrirlo.") from error
        raise HTTPException(503, "No se pudo acceder a las conversaciones.") from error
    except (URLError, TimeoutError) as error:
        raise HTTPException(503, "No se pudo acceder a las conversaciones.") from error


@router.get("")
def listar(sesion: Sesion):
    datos = elastic(f"{indice()}/_search", "POST", {
        "size": 100,
        "query": {"term": {"propietario.keyword": huella(sesion)}},
        "sort": [{"fecha": {"order": "desc", "unmapped_type": "date"}}],
        "_source": ["id", "titulo"],
    })
    return [h["_source"] for h in datos["hits"]["hits"]] if datos else []


@router.get("/{chat_id}", response_model=Chat)
def abrir(chat_id: UUID, sesion: Sesion):
    datos = elastic(documento(sesion, chat_id), "GET")
    if datos is None:
        raise HTTPException(404, "Ese chat ya no está disponible.")
    return datos["_source"]


@router.put("/{chat_id}", response_model=Chat)
def guardar(chat_id: UUID, sesion: Sesion, chat: Chat):
    url = documento(sesion, chat_id)
    actual = elastic(url, "GET")
    if actual is None and chat.revision == 0:
        control = "op_type=create"
    elif actual and actual["_source"].get("revision") == chat.revision:
        control = f'if_seq_no={actual["_seq_no"]}&if_primary_term={actual["_primary_term"]}'
    else:
        raise HTTPException(409, "El chat cambió en otra pestaña. Vuelve a abrirlo.")
    chat.revision += 1
    datos = chat.model_dump()
    for mensaje in datos["mensajes"]:
        mensaje.pop("recuperados", None)
    elastic(f"{url}?refresh=wait_for&{control}", "PUT", {
        **datos,
        "id": str(chat_id),
        "propietario": huella(sesion),
        "fecha": datetime.now(timezone.utc).isoformat(),
    })
    return chat


@router.delete("/{chat_id}", status_code=204)
def borrar(chat_id: UUID, sesion: Sesion):
    elastic(f"{documento(sesion, chat_id)}?refresh=wait_for", "DELETE")
    return Response(status_code=204)
