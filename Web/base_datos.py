import atexit
import os
import threading
import unicodedata
from pathlib import Path

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


WEB = Path(__file__).resolve().parent
DATOS = Path(os.environ.get("ENGINEX_DATA_DIR", WEB.parent / "data")).resolve()
MANUALES = DATOS / "docs"
IMAGENES = DATOS / "images"
TAMANO_PAGINA = 9
CLAVE_MODELO = """
    regexp_replace(lower(CASE
        WHEN starts_with(lower(modelo), lower(marca) || ' ')
        THEN substr(modelo, length(marca) + 2)
        ELSE modelo
    END), '[^[:alnum:]]', '', 'g')
"""


_pool = None
_pool_lock = threading.Lock()


def _obtener_pool():
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                _pool = ConnectionPool(
                    kwargs={
                        "host": os.environ.get("ENGINEX_DB_HOST", "127.0.0.1"),
                        "port": int(os.environ.get("ENGINEX_DB_PORT", "55432")),
                        "dbname": os.environ.get("ENGINEX_DB_NAME", "enginex_web"),
                        "user": os.environ.get("ENGINEX_DB_USER", "enginex"),
                        "password": os.environ.get("ENGINEX_DB_PASSWORD", "enginex-local"),
                        "connect_timeout": 3,
                        "row_factory": dict_row,
                    },
                    min_size=1,
                    max_size=10,
                    open=True,
                )
                atexit.register(_pool.close)
    return _pool


def conectar():
    return _obtener_pool().connection()


def texto_busqueda(texto):
    texto = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return "".join(letra for letra in texto.lower() if letra.isalnum())


def buscar_coches(conexion, filtros):
    desplazamiento = (filtros["pagina"] - 1) * TAMANO_PAGINA
    parametros = {
        **filtros,
        "q": f"%{texto_busqueda(filtros['q'])}%",
        "anio": filtros["anio"] or 0,
        "limite": TAMANO_PAGINA,
        "desplazamiento": desplazamiento,
    }
    coches = conexion.execute(f"""
        WITH fichas AS (
            SELECT *, {CLAVE_MODELO} AS clave_modelo
            FROM catalogo WHERE ruta_pdf <> ''
        ), rangos AS (
            SELECT *, min(anio) OVER modelo AS primer_anio,
                      max(anio_hasta) OVER modelo AS ultimo_anio
            FROM fichas
            WINDOW modelo AS (PARTITION BY marca, clave_modelo)
        ), modelos AS (
            SELECT DISTINCT ON (marca, clave_modelo)
                   ruta_pdf, codigo, marca, modelo, clave_modelo, ruta_imagenes, primer_anio, ultimo_anio
            FROM rangos
            WHERE busqueda LIKE %(q)s
              AND (%(marca)s = '' OR marca = %(marca)s)
              AND (%(anio)s = 0 OR %(anio)s BETWEEN anio AND anio_hasta)
              AND (%(combustible)s = '' OR combustible = %(combustible)s)
            ORDER BY marca, clave_modelo, anio_hasta DESC NULLS LAST,
                     (ruta_pdf LIKE '%%navigation%%'), ruta_pdf, codigo
        )
        SELECT *, count(*) OVER () AS total FROM modelos
        ORDER BY ultimo_anio DESC NULLS LAST, marca, clave_modelo
        LIMIT %(limite)s OFFSET %(desplazamiento)s
    """, parametros).fetchall()
    total = coches[0]["total"] if coches else 0
    return coches, total, desplazamiento + len(coches) < total


def opciones_filtros(conexion):
    marcas = conexion.execute("SELECT DISTINCT marca FROM catalogo WHERE ruta_pdf <> '' ORDER BY marca").fetchall()
    anios = conexion.execute("""
        SELECT DISTINCT generate_series(anio, anio_hasta) AS anio
        FROM catalogo WHERE ruta_pdf <> '' ORDER BY anio DESC
    """).fetchall()
    combustibles = conexion.execute("""
        SELECT DISTINCT combustible FROM catalogo
        WHERE ruta_pdf <> '' AND combustible <> '' ORDER BY combustible
    """).fetchall()
    return marcas, anios, combustibles


def ficha_coche(conexion, ruta_pdf, codigo):
    return conexion.execute("""
        SELECT * FROM catalogo
        WHERE ruta_pdf = %s AND ruta_pdf <> '' AND (%s = '' OR codigo = %s)
        ORDER BY codigo LIMIT 1
    """, (ruta_pdf, codigo, codigo)).fetchone()


def fichas_modelo(conexion, coche):
    return conexion.execute(f"""
        SELECT * FROM catalogo
        WHERE marca = %s AND ruta_pdf <> '' AND {CLAVE_MODELO} = (
            SELECT {CLAVE_MODELO} FROM catalogo WHERE ruta_pdf = %s AND codigo = %s
        )
        ORDER BY anio DESC NULLS LAST, (ruta_pdf LIKE '%%navigation%%'), ruta_pdf, codigo
    """, (coche["marca"], coche["ruta_pdf"], coche["codigo"])).fetchall()


def foto_coche(conexion, marca, modelo, anio=0):
    prefijo = marca.lower() + " "
    sin_marca = modelo[len(prefijo):].lstrip() if modelo.lower().startswith(prefijo) else modelo
    clave = "".join(c for c in sin_marca.lower() if c.isalnum())
    if not clave:
        return None
    fila = conexion.execute(f"""
        SELECT ruta_imagenes FROM catalogo
        WHERE lower(marca) = lower(%s)
          AND ruta_pdf <> ''
          AND ruta_imagenes <> ''
          AND {CLAVE_MODELO} = %s
        ORDER BY (%s <> 0 AND %s BETWEEN anio AND anio_hasta) DESC,
                 anio_hasta DESC NULLS LAST,
                 (ruta_pdf LIKE '%%navigation%%'),
                 ruta_pdf,
                 codigo
        LIMIT 1
    """, (marca, clave, anio, anio)).fetchone()
    return fila["ruta_imagenes"] if fila else None
