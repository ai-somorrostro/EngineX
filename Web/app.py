import hashlib
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote, urlencode

import psycopg
from flask import Flask, Response, abort, redirect, render_template, request, send_file

try:
    from PIL import Image
except ImportError:
    Image = None

from base_datos import (
    IMAGENES,
    MANUALES,
    buscar_coches,
    conectar,
    ficha_coche,
    fichas_modelo,
    foto_coche,
    opciones_filtros,
)


FOTO = re.compile(r"\d+_[a-zA-Z0-9-]+_principal_\d{3}\.png")
CAMPOS_FICHA = {
    "enginePowerBhp": "Potencia",
    "engineFuelType": "Combustible",
    "gearboxType": "Cambio",
    "drivetrain": "Tracción",
    "engineDisplacement": "Cilindrada",
    "seats": "Plazas",
    "bodyType": "Carrocería",
    "categoria": "Categoría",
}
TRACCIONES = {
    "AllWheelDriveConfiguration": "Total",
    "RearWheelDriveConfiguration": "Trasera",
    "FrontWheelDriveConfiguration": "Delantera",
}


CHAT_API = os.environ.get("ENGINEX_CHAT_API_URL", "http://127.0.0.1:8000").rstrip("/")
app = Flask(__name__)


def _fotos_lobato(estado):
    carpeta = os.path.join(app.static_folder, "lobato", estado)
    if not os.path.isdir(carpeta):
        return []
    extensiones = (".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif")
    return sorted(
        f"/static/lobato/{estado}/{nombre}"
        for nombre in os.listdir(carpeta)
        if nombre.lower().endswith(extensiones)
    )


@app.context_processor
def datos_lobato():
    return {
        "lobato_quieto": _fotos_lobato("quieto"),
        "lobato_pensando": _fotos_lobato("pensando"),
        "lobato_hablando": _fotos_lobato("hablando"),
    }


def leer_filtros():
    args = request.args
    try:
        anio = int(args["anio"]) if args.get("anio") else None
        pagina = int(args.get("pagina", "1"))
    except ValueError:
        abort(422)
    if pagina < 1 or (anio is not None and not 1886 <= anio <= 2100):
        abort(422)
    return {
        "q": args.get("q", "")[:100],
        "marca": args.get("marca", "")[:40],
        "anio": anio,
        "combustible": args.get("combustible", "")[:40],
        "pagina": pagina,
    }


def consulta_catalogo(filtros):
    return urlencode({k: v for k, v in filtros.items() if k != "pagina" and v})


def rutas_fotos(ruta):
    if not ruta:
        return
    for foto in sorted((IMAGENES / ruta).glob("*_principal_*.png")):
        if FOTO.fullmatch(foto.name) and foto.is_file():
            yield f"/fotos/{quote(foto.relative_to(IMAGENES).as_posix())}"


def especificaciones(coche):
    datos = dict(coche["datos"], engineFuelType=coche["combustible"])
    if datos.get("enginePowerBhp"):
        datos["enginePowerBhp"] += " hp"
    if datos.get("drivetrain"):
        partes = [parte.strip() for parte in datos["drivetrain"].split("/")]
        datos["drivetrain"] = " / ".join(TRACCIONES.get(parte, parte) for parte in partes)
    return [(etiqueta, datos[campo]) for campo, etiqueta in CAMPOS_FICHA.items() if datos.get(campo)]


def contexto_resultados(conexion, filtros):
    coches, total, siguiente = buscar_coches(conexion, filtros)
    for coche in coches:
        portada = next(rutas_fotos(coche["ruta_imagenes"]), None)
        coche["portada"] = f"{portada}?w=640" if portada else None
    return {
        "coches": coches,
        "total": total,
        "siguiente": siguiente,
        "filtros": filtros,
        "consulta": consulta_catalogo(filtros),
    }


@app.get("/")
def catalogo():
    filtros = leer_filtros()
    with conectar() as conexion:
        contexto = contexto_resultados(conexion, filtros)
        marcas, anios, carburantes = opciones_filtros(conexion)
    return render_template(
        "catalogo.html",
        **contexto,
        seccion="inicio",
        marcas=marcas,
        anios=anios,
        carburantes=carburantes,
    )


@app.get("/catalogo")
def redirigir_catalogo():
    filtros = leer_filtros()
    consulta = consulta_catalogo(filtros)
    return redirect(f"/?{consulta}#catalogo" if consulta else "/#catalogo", code=307)


@app.get("/catalogo/resultados")
def resultados():
    filtros = leer_filtros()
    with conectar() as conexion:
        contexto = contexto_resultados(conexion, filtros)
    return render_template("resultados.html", **contexto)


def agrupar_por_anio(fichas):
    por_anio = {}
    for ficha in fichas:
        if ficha["anio"] is None:
            continue
        for anio in range(ficha["anio"], ficha["anio_hasta"] + 1):
            por_anio.setdefault(anio, []).append(ficha)
    return por_anio


@app.get("/coches/<path:ruta>")
def detalle(ruta):
    filtros = leer_filtros()
    if "/" not in ruta:
        # Los enlaces antiguos apuntaban al modelo. Ahora llevan a sus manuales.
        filtros["q"] = ruta[:100]
        consulta = consulta_catalogo(filtros)
        return redirect(f"/?{consulta}#catalogo" if consulta else "/#catalogo", code=307)

    with conectar() as conexion:
        coche = ficha_coche(conexion, ruta, request.args.get("codigo", ""))
        if coche is None:
            abort(404)
        fichas = fichas_modelo(conexion, coche)

    por_anio = agrupar_por_anio(fichas)
    edicion = coche["anio"]
    if "edicion" in request.args:
        edicion = request.args.get("edicion", type=int)
        if edicion not in por_anio:
            abort(404)
    elif coche in por_anio.get(filtros["anio"], []):
        edicion = filtros["anio"]
    mismo_anio = por_anio.get(edicion, [coche])
    if coche not in mismo_anio:
        coche = mismo_anio[0]
    return render_template(
        "ficha.html",
        seccion="catalogo",
        coche=coche,
        consulta=consulta_catalogo(filtros),
        especificaciones=especificaciones(coche),
        manual=f"/manuales/{quote(coche['ruta_pdf'])}",
        fotos=list(rutas_fotos(coche["ruta_imagenes"])),
        edicion=edicion,
        anios=sorted(por_anio, reverse=True),
        filtros=filtros,
        codigo=request.args.get("codigo", ""),
        otros_manuales=[ficha["ruta_pdf"] for ficha in mismo_anio if ficha != coche],
    )


def archivo_local(carpeta, ruta, extension):
    carpeta = carpeta.resolve()
    archivo = (carpeta / ruta).resolve()
    if archivo.is_relative_to(carpeta) and archivo.suffix.lower() == extension and archivo.is_file():
        return archivo
    return None


def reenviar_chat(ruta, timeout=90, *, streaming=False):
    consulta = f"?{request.query_string.decode()}" if request.query_string else ""
    destino = f"{CHAT_API}/{ruta.lstrip('/')}{consulta}"
    cabeceras = {}
    for nombre in ("Content-Type", "X-Chat-Session"):
        if valor := request.headers.get(nombre):
            cabeceras[nombre] = valor
    cuerpo = request.get_data() if request.method in ("POST", "PUT") else None
    peticion = urllib.request.Request(destino, data=cuerpo, headers=cabeceras, method=request.method)
    try:
        if streaming:
            resp = urllib.request.urlopen(peticion, timeout=timeout)

            def emitir():
                with resp:
                    yield from resp

            respuesta = Response(emitir(), status=resp.status, content_type=resp.headers.get("Content-Type"))
            respuesta.call_on_close(resp.close)
            respuesta.headers["X-Accel-Buffering"] = "no"
            return respuesta
        with urllib.request.urlopen(peticion, timeout=timeout) as resp:
            return Response(resp.read(), status=resp.status, content_type=resp.headers.get("Content-Type"))
    except urllib.error.HTTPError as error:
        return Response(error.read(), status=error.code, content_type=error.headers.get("Content-Type", "application/json"))
    except (urllib.error.URLError, TimeoutError):
        return {"detail": "El asistente no está disponible en este momento."}, 503


def servir_archivo(carpeta, ruta, extension, respaldo=None):
    archivo = archivo_local(carpeta, ruta, extension)
    if archivo:
        return send_file(archivo)
    if respaldo:
        return reenviar_chat(f"{respaldo}/{quote(ruta)}")
    abort(404)


@app.get("/manuales/<path:ruta>")
def ver_manual(ruta):
    return servir_archivo(MANUALES, ruta, ".pdf", "manuales")


@app.get("/imagenes/<path:ruta>")
def ver_imagen_manual(ruta):
    return servir_archivo(IMAGENES, ruta, ".png", "imagenes")


CACHE_FOTOS = Path(app.root_path) / ".cache_fotos"


def servir_miniatura(archivo, ancho):
    CACHE_FOTOS.mkdir(parents=True, exist_ok=True)
    clave = hashlib.sha1(f"{archivo}:{ancho}".encode()).hexdigest()
    destino = CACHE_FOTOS / f"{clave}.webp"
    if not destino.exists() or destino.stat().st_mtime < archivo.stat().st_mtime:
        temporal = CACHE_FOTOS / f"{clave}.{os.getpid()}.tmp.webp"
        with Image.open(archivo) as imagen:
            imagen.thumbnail((ancho, ancho), Image.Resampling.LANCZOS)
            imagen.save(temporal, format="WEBP", quality=82, method=4)
        os.replace(temporal, destino)
    return send_file(destino, mimetype="image/webp", max_age=86400)


@app.get("/fotos/<path:ruta>")
def ver_foto(ruta):
    archivo = archivo_local(IMAGENES, ruta, ".png")
    if archivo:
        ancho = request.args.get("w", type=int)
        if ancho and 200 <= ancho <= 1200 and Image is not None:
            return servir_miniatura(archivo, ancho)
        return send_file(archivo, max_age=86400)
    abort(404)


@app.get("/api/coche/foto")
def api_coche_foto():
    marca = request.args.get("marca", "").strip()[:40]
    modelo = request.args.get("modelo", "").strip()[:80]
    anio = request.args.get("anio", type=int) or 0
    if not marca or not modelo:
        return {"foto": None}
    with conectar() as conexion:
        ruta_imagenes = foto_coche(conexion, marca, modelo, anio)
    foto = next(rutas_fotos(ruta_imagenes), None) if ruta_imagenes else None
    return {"foto": foto}


@app.get("/api/chat/catalogo")
def chat_catalogo():
    return reenviar_chat("catalogo")


@app.get("/api/chat/anios")
def chat_anios():
    return reenviar_chat("chat/anios")


@app.post("/api/chat/respuesta")
def chat_respuesta():
    return reenviar_chat("chat/respuesta")


@app.post("/api/chat/respuesta/progreso")
def chat_respuesta_progreso():
    return reenviar_chat("chat/respuesta/progreso", timeout=180, streaming=True)


@app.post("/api/chat/interpretar")
def chat_interpretar():
    return reenviar_chat("chat/interpretar")


@app.post("/api/chat/ping")
def chat_ping():
    return reenviar_chat("chat/ping")


@app.post("/api/chat/cargar")
def chat_cargar():
    return reenviar_chat("chat/cargar")


@app.post("/api/chat/descargar")
def chat_descargar():
    return reenviar_chat("chat/descargar")


@app.get("/api/chat/conversaciones")
def chat_conversaciones():
    return reenviar_chat("conversaciones")


@app.route("/api/chat/conversaciones/<chat_id>", methods=["GET", "PUT", "DELETE"])
def chat_conversacion(chat_id):
    return reenviar_chat(f"conversaciones/{quote(chat_id, safe='')}")


@app.get("/nosotros")
def nosotros():
    return render_template("nosotros.html", seccion="nosotros")


@app.get("/asistente")
def asistente():
    return render_template("base.html", seccion="asistente")


@app.get("/videollamada")
def videollamada():
    return render_template("videollamada.html")


@app.post("/api/videollamada/consultar")
def videollamada_consultar():
    return reenviar_chat("videollamada/consultar", timeout=180)


@app.post("/api/videollamada/cargar")
def videollamada_cargar():
    return reenviar_chat("videollamada/cargar")


@app.post("/api/videollamada/descargar")
def videollamada_descargar():
    return reenviar_chat("videollamada/descargar")


@app.errorhandler(psycopg.Error)
def error_base_datos(error):
    app.logger.error("Error al consultar PostgreSQL", exc_info=error)
    return render_template("error.html"), 503
