"""Descarga automática de los manuales de propietario (PDF) desde Mazda USA."""

import sys
import time
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://www.mazdausa.com"
URL_MODELOS = f"{BASE_URL}/api/vehicles/{{anio}}/all"
URL_MANUALES = f"{BASE_URL}/owners/how-to-use-my-mazda"
CARPETA_SALIDA = Path(__file__).resolve().parents[2] / "data" / "docs" / "mazda"

ANIOS_POR_DEFECTO = ["2026"]
HEADERS = {"User-Agent": "Mozilla/5.0"}
PAUSA_SEGUNDOS = 1.0


def obtener_modelos(sesion: requests.Session, anio: str) -> list[dict]:
    """Consulta la API de Mazda para listar los modelos disponibles de un año."""
    resp = sesion.get(URL_MODELOS.format(anio=anio), timeout=20)
    resp.raise_for_status()
    return resp.json().get("body", [])


def buscar_links_manual(sesion: requests.Session, anio: str, codigo_modelo: str) -> list[str]:
    """Abre la ficha del modelo y extrae los enlaces PDF del manual del vehículo."""
    resp = sesion.get(URL_MANUALES, params={"year": anio, "mc": codigo_modelo}, timeout=30)
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "lxml")
    enlaces = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        texto = a.get_text(" ", strip=True).lower()
        # Filtramos para bajar solo el manual del coche y evitar guías genéricas (CarPlay, Connect, etc.).
        es_manual = "owner's manual" in texto or "owners manual" in texto
        if href.lower().endswith(".pdf") and es_manual and "mazda connect" not in texto:
            enlaces.append(urljoin(BASE_URL, href))
    return enlaces


def descargar_pdf(sesion: requests.Session, url: str, carpeta: Path) -> None:
    """Descarga un PDF en streaming si aún no existe en la carpeta destino."""
    nombre = Path(url.split("?")[0]).name
    destino = carpeta / nombre
    if destino.exists():
        print(f"  [OMITIDO] Ya existe: {nombre}")
        return

    print(f"  [DESCARGANDO] {nombre}")
    temporal = destino.with_suffix(".pdf.part")
    with sesion.get(url, stream=True, timeout=60) as resp:
        resp.raise_for_status()
        with temporal.open("wb") as archivo:
            for trozo in resp.iter_content(chunk_size=1024 * 64):
                if trozo:
                    archivo.write(trozo)
    # Renombramos al final para evitar archivos incompletos si se corta la descarga.
    temporal.rename(destino)


def main() -> None:
    anios = sys.argv[1:] or ANIOS_POR_DEFECTO
    CARPETA_SALIDA.mkdir(parents=True, exist_ok=True)

    with requests.Session() as sesion:
        sesion.headers.update(HEADERS)

        for anio in anios:
            print(f"\n=== Año {anio} ===")
            for modelo in obtener_modelos(sesion, anio):
                codigo = modelo["code"]
                titulo = modelo["title"]
                print(f"- {titulo} ({codigo})")

                try:
                    for url_pdf in buscar_links_manual(sesion, anio, codigo):
                        descargar_pdf(sesion, url_pdf, CARPETA_SALIDA)
                except requests.RequestException as err:
                    print(f"  [ERROR] {titulo}: {err}")

                time.sleep(PAUSA_SEGUNDOS)


if __name__ == "__main__":
    main()
