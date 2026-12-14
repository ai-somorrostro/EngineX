import csv
import re
from pathlib import Path

from rag.loader import image_folder


def consultar_catalogo(raiz, manuales, pregunta, marca=""):
    modelos = {}
    potencia = {}
    for archivo in manuales.glob("*/*.pdf"):
        relativo = archivo.relative_to(manuales)
        nombre = image_folder(relativo, Path()).name
        modelos.setdefault(relativo.parts[0].casefold(), set()).add(nombre.upper())

    for archivo in raiz.glob("*.csv"):
        with archivo.open(encoding="utf-8-sig", newline="") as fuente:
            for fila in csv.DictReader(fuente):
                fabricante = (fila.get("make") or "").strip().casefold()
                nombre = (fila.get("model") or "").strip().upper()
                if not fabricante or not nombre:
                    continue
                nombre = nombre.removeprefix(fabricante.upper() + " ")
                modelos.setdefault(fabricante, set()).add(nombre)
                valores = (fila.get("enginePowerBhp") or "").split("/")
                valores = [float(v) for v in valores if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", v.strip())]
                if valores and max(valores) > 0:
                    clave = (fabricante, nombre)
                    potencia[clave] = max(potencia.get(clave, 0), *valores)

    texto = pregunta.casefold()
    marca = marca.strip().casefold()
    mencionadas = [m for m in modelos if re.search(rf"\b{re.escape(m)}\b", texto)]
    if not mencionadas:
        mencion = re.search(r"\b(?:coches|modelos|vehículos)\s+de\s+([\w-]+)", texto)
        if mencion and mencion[1] not in {"la", "más"}:
            mencionadas = [mencion[1]]
    filtro = mencionadas or ([marca] if marca else [])
    filas = [(m, nombre) for m in sorted(modelos) if not filtro or m in filtro for nombre in sorted(modelos[m])]
    ranking = bool(re.search(r"\b(?:potencia|caballos|bhp|horsepower|hp|potentes)\b", texto))
    if ranking:
        filas = sorted((clave for clave in filas if clave in potencia), key=lambda clave: -potencia[clave])[:10]
        mensaje = "Potencia máxima por modelo según el CSV disponible (bhp)." if filas else "No hay datos de potencia para esa marca."
    else:
        mensaje = "Modelos del catálogo y los manuales." if filas else "No hay modelos registrados para esa marca."
    return {"mensaje": mensaje, "coches": [
        {"marca": m.title(), "modelo": nombre, "potencia": potencia.get((m, nombre)) if ranking else None}
        for m, nombre in filas
    ]}
