"""Carga mazda-catalogo.csv en PostgreSQL con las rutas de sus archivos."""

import argparse
import csv
from pathlib import Path

from psycopg.types.json import Jsonb

from base_datos import DATOS, IMAGENES, MANUALES, conectar, texto_busqueda


CSV = DATOS / "csv" / "mazda-catalogo.csv"
COMBUSTIBLES = {
    "Gasoline": "Gasolina",
    "Diesel": "Diésel",
    "Electric": "Eléctrico",
    "Plug-in Hybrid (Gasoline/Electric)": "Híbrido enchufable",
}


def ruta_relativa(valor, carpeta):
    if not valor:
        return ""
    ruta = Path(valor)
    if not ruta.is_absolute():
        if ruta.parts[:1] == ("data",):
            ruta = ruta.relative_to("data")
        ruta = DATOS / ruta
    ruta = ruta.resolve()
    raiz = carpeta.resolve()
    if not ruta.is_relative_to(raiz):
        raise ValueError(f"{valor} debe estar en {carpeta}")
    return ruta.relative_to(raiz).as_posix()


def leer_filas():
    with CSV.open(encoding="utf-8-sig", newline="") as fuente:
        lector = csv.DictReader(fuente)
        if lector.fieldnames:
            lector.fieldnames = [campo.strip() for campo in lector.fieldnames]
        requeridas = {"make", "model", "ruta_pdf", "ruta_imagenes"}
        if not requeridas.issubset(lector.fieldnames or ()):
            raise ValueError("El CSV debe incluir marca, modelo y las rutas de PDF e imágenes")

        for registro in lector:
            fila = {k: (v or "").strip() for k, v in registro.items() if k is not None}
            if not any(fila.values()):
                continue
            try:
                yield preparar_fila(fila)
            except ValueError as error:
                raise ValueError(f"{CSV.name}, línea {lector.line_num}. {error}") from error


def preparar_fila(fila):
    marca, modelo = fila["make"].title(), fila["model"]
    if not marca or not modelo:
        raise ValueError("Falta la marca o el modelo")

    # Mazda identifica algunas revisiones de mitad de año con .5. El JSON conserva esa edición.
    inicio = fila.get("yearFrom") or fila.get("yearTo")
    fin = fila.get("yearTo") or inicio
    anio = int(inicio.removesuffix(".5")) if inicio else None
    anio_hasta = int(fin.removesuffix(".5")) if fin else None
    if anio is not None and not 1886 <= anio <= anio_hasta <= 2100:
        raise ValueError("El intervalo de años es inválido")

    pdf = ruta_relativa(fila["ruta_pdf"], MANUALES)
    if pdf and (Path(pdf).suffix.lower() != ".pdf" or not (MANUALES / pdf).is_file()):
        raise ValueError(f"No se encuentra el PDF {fila['ruta_pdf']}")
    imagenes = ruta_relativa(fila["ruta_imagenes"], IMAGENES)

    combustible = fila.get("engineFuelType", "")
    if not combustible and fila.get("es_ev", "").lower() == "true":
        combustible = "Electric"
    combustible = COMBUSTIBLES.get(combustible, combustible)
    codigo = fila.get("codigo_modelo") or texto_busqueda(f"{modelo} {inicio or ''}")
    busqueda = texto_busqueda(f"{marca} {modelo} {anio or ''}")
    return pdf, codigo, marca, modelo, anio, anio_hasta, imagenes, combustible, busqueda, Jsonb(fila)


def importar(si_vacio=False):
    with conectar() as conexion, conexion.transaction(), conexion.cursor() as cursor:
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS catalogo (
                ruta_pdf TEXT NOT NULL,
                codigo TEXT NOT NULL,
                marca TEXT NOT NULL,
                modelo TEXT NOT NULL,
                anio INTEGER,
                anio_hasta INTEGER,
                ruta_imagenes TEXT NOT NULL,
                combustible TEXT NOT NULL,
                busqueda TEXT NOT NULL,
                datos JSONB NOT NULL,
                PRIMARY KEY (ruta_pdf, codigo)
            );
        """)
        if si_vacio:
            cursor.execute("SELECT 1 FROM catalogo LIMIT 1")
            if cursor.fetchone() is not None:
                print("Catálogo ya poblado; se omite la reimportación.")
                return

        filas = list(leer_filas())
        if not filas:
            raise SystemExit(f"No hay fichas en {CSV}")
        cursor.execute("TRUNCATE catalogo")
        cursor.executemany("INSERT INTO catalogo VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)", filas)

    con_manual = sum(bool(fila[0]) for fila in filas)
    print(f"Importadas {len(filas)} filas, {con_manual} con manual.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Importa el catálogo Mazda a PostgreSQL.")
    parser.add_argument(
        "--si-vacio",
        action="store_true",
        help="Solo importa si la tabla catalogo está vacía o no existe.",
    )
    args = parser.parse_args()
    importar(si_vacio=args.si_vacio)
