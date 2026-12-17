"""Comprobaciones reproducibles del contrato del asistente con datos de prueba."""
import argparse
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

CASOS = [
    ("mazda-es", "Mazda", "CX-30", 2026, "es", "¿Qué supervisa el TPMS?", "respondida"),
    ("mazda-en", "Mazda", "CX-30", 2026, "en", "What does the TPMS monitor?", "respondida"),
    ("audi-es", "Audi", "Q7", 2026, "es", "¿Qué supervisa el TPMS?", "respondida"),
    ("audi-en", "Audi", "Q7", 2026, "en", "What does the TPMS monitor?", "respondida"),
    ("otro-anio-es", "Mazda", "CX-30", 2023, "es", "¿Qué supervisa el TPMS?", "respondida"),
    ("otro-anio-en", "Mazda", "CX-30", 2023, "en", "What does the TPMS monitor?", "respondida"),
    ("falta-evidencia", "Mazda", "CX-30", 2026, "es", "¿Quién ganó el Mundial de fútbol de 2010?", "sin_evidencia"),
    ("sin-manual", "Mazda", "CX-30", 2099, "es", "¿Qué supervisa el TPMS?", "sin_manual"),
    ("anio-ambiguo", "Mazda", "CX-30", None, "es", "¿Qué supervisa el TPMS?", "elegir_anio"),
]


def peticion(base, ruta, datos=None, metodo=None, cabeceras=None):
    if datos is not None:
        datos = json.dumps(datos).encode("utf-8")
    headers = {"Content-Type": "application/json", **(cabeceras or {})}
    req = Request(base + ruta, data=datos, method=metodo, headers=headers)
    try:
        with urlopen(req, timeout=165) as respuesta:
            return respuesta.status, json.loads(respuesta.read() or b"null")
    except HTTPError as error:
        return error.code, json.loads(error.read() or b"null")
    except (TimeoutError, URLError) as error:
        return 0, {"detail": str(error)}


def imprimir(**datos):
    print(json.dumps(datos, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--caso", action="append", help="Ejecutar solo el caso indicado")
    args = parser.parse_args()
    base = args.url.rstrip("/")
    for nombre, marca, modelo, anio, idioma, pregunta, esperado in CASOS:
        if args.caso and nombre not in args.caso:
            continue
        http, datos = peticion(base, "/chat/respuesta", {
            "pregunta":pregunta, "marca":marca, "modelo":modelo, "anio":anio,
        })
        fuentes = datos.get("fuentes", [])
        imprimir(caso=nombre, marca=marca, modelo=modelo, anio=anio, idioma=idioma,
                 pregunta=pregunta, esperado=esperado, http=http, observado=datos.get("estado"),
                 coincide=datos.get("estado")==esperado,
                 respuesta=datos.get("respuesta", datos.get("detail", "")),
                 paginas=[f["pagina"] for f in fuentes],
                 puntuaciones=[f.get("puntuacion") for f in fuentes],
                 recuperados=len(datos.get("recuperados", [])), anios=datos.get("anios"))
    http, datos = peticion(base, "/catalogo?" + urlencode({"pregunta":"Lístame los modelos de Mazda"}))
    imprimir(caso="catalogo", http=http, resultados=len(datos.get("coches", [])))
    http, _ = peticion(base, "/historial")
    imprimir(caso="historial-sin-credencial", http=http, protegido=http in (403,404))
    sesiones = [{"X-Chat-Session": str(uuid4())} for _ in range(2)]
    ruta = "/conversaciones/" + str(uuid4())
    creado, _ = peticion(base, ruta, {"titulo":"Prueba sintética","mensajes":[]}, "PUT", sesiones[0])
    propio, _ = peticion(base, ruta, cabeceras=sesiones[0])
    ajeno, _ = peticion(base, ruta, cabeceras=sesiones[1])
    borrado, _ = peticion(base, ruta, metodo="DELETE", cabeceras=sesiones[0])
    despues, _ = peticion(base, ruta, cabeceras=sesiones[0])
    imprimir(caso="aislamiento-y-borrado", creado=creado, propio=propio, ajeno=ajeno,
             borrado=borrado, despues=despues,
             coincide=(creado,propio,ajeno,borrado,despues)==(200,200,404,204,404))


if __name__ == "__main__":
    main()
