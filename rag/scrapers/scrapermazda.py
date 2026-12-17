"""Scraper Prefect para descargar manuales PDF, foto principal y ficha web de Mazda USA."""

import argparse
import csv
from datetime import datetime, timezone
from io import BytesIO
import json
import re
import threading
import time
from pathlib import Path
from urllib.parse import urljoin

from PIL import Image
import requests
from bs4 import BeautifulSoup
from prefect import flow, get_run_logger, task
from prefect.cache_policies import NO_CACHE
from prefect.futures import as_completed
from prefect.task_runners import ThreadPoolTaskRunner

from rag.loader import image_folder

BASE_URL = "https://www.mazdausa.com"
NEWS_URL = "https://news.mazdausa.com"
ROOT = Path(__file__).resolve().parents[2]
CARPETA_PDF = ROOT / "data" / "docs" / "mazda"
CARPETA_IMAGENES = ROOT / "data" / "images"
CSV_SALIDA = ROOT / "data" / "csv" / "mazda-catalogo.csv"
LOG_SCRAPER = ROOT / "data" / "logs" / "scraper" / "scrapermazda.log"
_LOG_LOCK = threading.Lock()


def _registrar_log_scraping(
    nivel: str, anio: str, modelo: str, pdf_estado: str, img_estado: str, status: int, duracion_ms: int, detalle: str = "",
) -> None:
    """Escribe una línea estructurada para la ingesta incremental de Logstash."""
    LOG_SCRAPER.parent.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S,%f")[:-3] + "Z"
    modelo_slug = "-".join(modelo.lower().split()) or "unknown"
    anio = anio.partition(".")[0]
    linea = f"{ts} {nivel} [mazda] {anio} {modelo_slug}: pdf={pdf_estado} img={img_estado} status={status} duration_ms={duracion_ms}"
    if detalle:
        linea += f" {detalle.replace(chr(10), ' ')}"
    with _LOG_LOCK, LOG_SCRAPER.open("a", encoding="utf-8") as f:
        f.write(linea + "\n")

HEADERS = {"User-Agent": "Mozilla/5.0"}
COLUMNAS = [
    "make", "model", "yearFrom", "yearTo", "codigo_modelo", "es_ev",
    "bodyType", "categoria", "enginePowerBhp", "engineFuelType",
    "gearboxType", "drivetrain", "seats", "engineDisplacement",
    "ruta_pdf", "ruta_imagenes",
]


def _texto(valor) -> str:
    if isinstance(valor, list):
        return " / ".join(dict.fromkeys(_texto(v) for v in valor if v))
    return "" if valor is None else str(valor).strip()


def obtener_anios(sesion: requests.Session) -> list[str]:
    """Lee los años disponibles en mazdausa.com o usa 2000..actual+1."""
    try:
        resp = sesion.get(f"{BASE_URL}/owners/how-to-use-my-mazda", timeout=20)
        resp.raise_for_status()
        anios = sorted(
            {t for o in BeautifulSoup(resp.text, "lxml").find_all("option") if re.fullmatch(r"(19|20)\d{2}(?:\.\d)?", t := o.get_text(strip=True))},
            key=float,
            reverse=True,
        )
        if anios:
            return anios
    except requests.RequestException:
        pass
    return [str(a) for a in range(datetime.now().year + 1, 1999, -1)]


def obtener_specs_web(sesion: requests.Session, titulo: str) -> dict[str, str]:
    """Extrae las especificaciones de `seoSchemaFromAem` si el modelo tiene ficha actual."""
    slug = "-".join(re.sub(r"\b(20\d{2}|mazda)\b", " ", titulo.lower()).split())
    resp = sesion.get(f"{BASE_URL}/vehicles/{slug}", timeout=25) if slug else None
    if not resp or resp.status_code != 200:
        return {}
    match = re.search(r"const seoSchemaFromAem = '(\[.*?\])';?", resp.text, re.S)
    if not match:
        return {}
    try:
        datos = json.loads(match.group(1).replace("\\'", "'"))
    except json.JSONDecodeError:
        return {}
    coche = next((x for x in datos if isinstance(x, dict) and x.get("@type") in ("Car", "Vehicle")), None)
    if not coche:
        return {}

    motores = coche.get("vehicleEngine") or []
    motores = motores if isinstance(motores, list) else [motores]
    hps = [str(p["value"]) for m in motores if isinstance(m, dict) and isinstance(p := m.get("enginePower"), dict) and p.get("value") is not None]
    cil = [f"{d['value']} L" for m in motores if isinstance(m, dict) and isinstance(d := m.get("engineDisplacement"), dict) and d.get("value") is not None]
    return {
        "bodyType": _texto(coche.get("bodyType")),
        "categoria": _texto(coche.get("vehicleConfiguration")),
        "enginePowerBhp": " / ".join(dict.fromkeys(hps)),
        "engineFuelType": _texto(coche.get("fuelType")),
        "gearboxType": _texto(coche.get("vehicleTransmission")),
        "drivetrain": _texto(coche.get("driveWheelConfiguration")).replace("https://schema.org/", ""),
        "seats": _texto(coche.get("seatingCapacity")),
        "engineDisplacement": " / ".join(dict.fromkeys(cil)),
    }


def obtener_foto_news(sesion: requests.Session, anio: str, titulo: str) -> str | None:
    """Busca en news.mazdausa.com la foto principal del modelo para ese año."""
    modelo = " ".join(re.sub(r"\b(20\d{2}|mazda)\b", " ", titulo.lower()).split())
    tokens = [t for t in modelo.split() if len(t) > 1]
    if not tokens:
        return None

    es_logo = lambda u: any(k in u.lower() for k in ("mazda-logo", "north-american-operations"))
    mejor = None
    for consulta in (f"{anio} {modelo}", modelo):
        resp = sesion.get(f"{NEWS_URL}/index.php", params={"s": "search_results", "query": consulta}, timeout=20)
        resp.raise_for_status()
        for item in BeautifulSoup(resp.text, "lxml").select("div.wd_search_result"):
            enlace = item.find("a", href=True)
            if not enlace:
                continue
            href, texto = enlace["href"].strip(), enlace.get_text(" ", strip=True)
            img = item.find("img")
            thumb = img.get("src") if img and img.get("src") and not es_logo(img["src"]) else None
            if not thumb and "/vehicles" not in href.lower():
                continue

            texto_norm = f"{texto} {href}".lower()
            puntos = (4 if all(re.search(rf"\b{re.escape(t)}\b", texto_norm) for t in tokens)
                      else 2 if re.search(rf"\b{re.escape(tokens[0])}\b", texto_norm) else 0)
            puntos += (3 if "/vehicles" in href.lower() and "#" not in href else 0) + (2 if anio in texto_norm else 0) + bool(thumb)
            if mejor is None or puntos > mejor[0]:
                mejor = (puntos, href, thumb)
        if mejor and mejor[0] >= 5:
            break

    if not mejor:
        return None
    pagina_url = urljoin(NEWS_URL, mejor[1].split("#")[0])
    foto = mejor[2]
    if not pagina_url.lower().endswith(".pdf"):
        pag = sesion.get(pagina_url, timeout=20)
        if pag.status_code == 200:
            zona = BeautifulSoup(pag.text, "lxml").find("main") or BeautifulSoup(pag.text, "lxml")
            for img in zona.find_all("img"):
                src = img.get("src") or ""
                if src and not es_logo(src) and (src.startswith(("/image/", "/file.php/")) or "prnewswire.com" in src):
                    foto = src
                    break
    if not foto:
        return None
    completa = urljoin(NEWS_URL, foto)
    return re.sub(r"([?&])p=thumbnail(&|$)", lambda m: m.group(1) if m.group(2) else "", completa).rstrip("?&") if "prnewswire.com" in completa else completa


def buscar_links_manual(sesion: requests.Session, anio: str, codigo: str) -> list[str]:
    """Devuelve los enlaces a manuales PDF del propietario para ese año y modelo."""
    resp = sesion.get(f"{BASE_URL}/owners/how-to-use-my-mazda", params={"year": anio, "mc": codigo}, timeout=30)
    resp.raise_for_status()
    return [
        urljoin(BASE_URL, a["href"].strip())
        for a in BeautifulSoup(resp.text, "lxml").find_all("a", href=True)
        if a["href"].strip().lower().endswith(".pdf")
        and any(k in (t := a.get_text(" ", strip=True).lower()) for k in ("owner's manual", "owners manual"))
        and "mazda connect" not in t
    ]


def descargar(sesion: requests.Session, url: str, destino: Path, es_png: bool = False) -> None:
    """Descarga un PDF o una imagen convertida a PNG si aún no existe."""
    if destino.exists():
        return
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporal = destino.with_suffix(f".{threading.get_ident()}.part")
    try:
        with sesion.get(url, stream=not es_png, timeout=30 if es_png else 60) as resp:
            resp.raise_for_status()
            if es_png:
                with Image.open(BytesIO(resp.content)) as im:
                    im.save(temporal, format="PNG")
            else:
                with temporal.open("wb") as f:
                    for trozo in resp.iter_content(chunk_size=65536):
                        if trozo:
                            f.write(trozo)
        temporal.replace(destino)
    except Exception:
        temporal.unlink(missing_ok=True)
        raise


def guardar_csv(filas_nuevas: list[dict[str, str]]) -> None:
    """Combina las filas nuevas con `mazda-catalogo.csv` sin perder registros previos."""
    if not filas_nuevas:
        return
    CSV_SALIDA.parent.mkdir(parents=True, exist_ok=True)
    existentes = {}
    if CSV_SALIDA.exists():
        with CSV_SALIDA.open(encoding="utf-8", newline="") as f:
            lector = csv.DictReader(f)
            if lector.fieldnames:
                lector.fieldnames = [c.strip() for c in lector.fieldnames]
            for r in lector:
                limpia = {c: (r.get(c) or "").strip() for c in COLUMNAS}
                existentes[(limpia["yearFrom"], limpia["codigo_modelo"], limpia["ruta_pdf"])] = limpia
    for r in filas_nuevas:
        existentes[(r["yearFrom"], r["codigo_modelo"], r["ruta_pdf"])] = r

    ordenadas = sorted(existentes.values(), key=lambda r: (-float(r["yearFrom"] or 0), r["model"], r["ruta_pdf"]))
    temporal = CSV_SALIDA.with_suffix(".csv.part")
    with temporal.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNAS)
        writer.writeheader()
        writer.writerows(ordenadas)
    temporal.replace(CSV_SALIDA)


@task(name="scrapear-anio", retries=2, retry_delay_seconds=10, cache_policy=NO_CACHE, task_run_name="anio-{anio}")
def scrapear_anio(
    anio: str,
    pausa_segundos: float = 1.0,
    descargar_fotos: bool = True,
    descargar_pdfs: bool = True,
) -> list[dict[str, str]]:
    """Scrapea todos los modelos de un año."""
    logger = get_run_logger()
    filas = []
    with requests.Session() as sesion:
        sesion.headers.update(HEADERS)
        t_inicio = time.monotonic()
        try:
            modelos = sesion.get(f"{BASE_URL}/api/vehicles/{anio}/all", timeout=20)
            modelos.raise_for_status()
        except requests.RequestException as err:
            estado_http = err.response.status_code if err.response is not None else 0
            _registrar_log_scraping(
                "ERROR", anio, "listado", "SKIP", "SKIP", estado_http,
                int((time.monotonic() - t_inicio) * 1000), str(err),
            )
            logger.warning(f"Año {anio} omitido: {err}")
            return []
        for m in modelos.json().get("body", []):
            codigo, titulo = m["code"], m["title"]
            logger.info(f"[{anio}] {titulo} ({codigo})")
            t0 = time.monotonic()
            pdf_estado, img_estado, http_status = "SKIP", "SKIP", 200
            try:
                enlaces = buscar_links_manual(sesion, anio, codigo)
                specs = obtener_specs_web(sesion, titulo)
                url_foto = obtener_foto_news(sesion, anio, titulo) if descargar_fotos else None
                base = {
                    "make": "MAZDA", "model": titulo, "yearFrom": anio, "yearTo": anio,
                    "codigo_modelo": codigo, "es_ev": str(bool(m.get("isEvModel", False))).lower(),
                    **{c: specs.get(c, "") for c in COLUMNAS[6:14]},
                }
                if not enlaces:
                    pdf_estado = "NONE"
                    filas.append({**base, "ruta_pdf": "", "ruta_imagenes": ""})
                for url_pdf in enlaces:
                    destino_pdf = CARPETA_PDF / Path(url_pdf.split("?")[0]).name
                    if descargar_pdfs:
                        descargar(sesion, url_pdf, destino_pdf)
                        pdf_estado = "OK"
                    carpeta_img = image_folder(Path("mazda") / destino_pdf.name, CARPETA_IMAGENES)
                    if url_foto:
                        try:
                            descargar(sesion, url_foto, carpeta_img / f"1_{carpeta_img.name}_principal_001.png", es_png=True)
                            img_estado = "OK"
                        except (requests.RequestException, OSError) as err:
                            img_estado = "ERR"
                            logger.warning(f"Sin foto para {titulo} ({anio}): {err}")
                    filas.append({**base, "ruta_pdf": destino_pdf.relative_to(ROOT).as_posix(), "ruta_imagenes": carpeta_img.relative_to(ROOT).as_posix()})
                _registrar_log_scraping(
                    "INFO", anio, titulo, pdf_estado, img_estado, http_status, int((time.monotonic() - t0) * 1000),
                )
            except requests.RequestException as err:
                status_err = getattr(getattr(err, "response", None), "status_code", 500) or 500
                _registrar_log_scraping(
                    "ERROR", anio, titulo, "ERR", img_estado, status_err, int((time.monotonic() - t0) * 1000), str(err),
                )
                logger.error(f"Error en {titulo} ({anio}): {err}")
            if pausa_segundos > 0:
                time.sleep(pausa_segundos)
    logger.info(f"Año {anio} listo: {len(filas)} filas")
    return filas


def _filtrar_anios(anios: list[str], anio_desde: int | None, anio_hasta: int | None) -> list[str]:
    if anio_desde is not None and anio_hasta is not None and anio_desde > anio_hasta:
        raise ValueError("anio_desde no puede ser mayor que anio_hasta")
    return [a for a in anios if (anio_desde is None or float(a) >= anio_desde) and (anio_hasta is None or int(float(a)) <= anio_hasta)]


@flow(name="scraper-mazda", task_runner=ThreadPoolTaskRunner(max_workers=32))
def scraper_mazda_flow(
    anio_desde: int | None = None,
    anio_hasta: int | None = None,
    max_workers: int = 4,
    pausa_segundos: float = 1.0,
    descargar_fotos: bool = True,
    descargar_pdfs: bool = True,
    anios: list[str] | None = None,
    actualizar_csv: bool = True,
) -> int:
    """Descarga manuales y foto principal de Mazda en paralelo por rango de años."""
    logger = get_run_logger()
    CARPETA_PDF.mkdir(parents=True, exist_ok=True)
    workers = max(1, max_workers)

    if anios:
        objetivo = [str(a) for a in anios]
    else:
        with requests.Session() as sesion:
            sesion.headers.update(HEADERS)
            objetivo = _filtrar_anios(obtener_anios(sesion), anio_desde, anio_hasta)
    if not objetivo:
        logger.warning("No hay años en el rango indicado")
        return 0

    logger.info(f"Scrapeando {len(objetivo)} años ({objetivo[-1]}..{objetivo[0]}) con {workers} workers")
    total, en_curso = 0, []
    for anio in objetivo:
        if len(en_curso) >= workers:
            hecho = next(as_completed(en_curso))
            en_curso.remove(hecho)
            filas = hecho.result()
            if actualizar_csv:
                guardar_csv(filas)
            total += len(filas)
        en_curso.append(scrapear_anio.submit(anio, pausa_segundos, descargar_fotos, descargar_pdfs))

    for hecho in as_completed(en_curso):
        filas = hecho.result()
        if actualizar_csv:
            guardar_csv(filas)
        total += len(filas)
    logger.info("Completado: %d filas %s", total, "guardadas" if actualizar_csv else "obtenidas")
    return total


def main() -> int:
    parser = argparse.ArgumentParser(description="Scraper Prefect de Mazda USA.")
    parser.add_argument("--desde", "--anio-desde", dest="desde", type=int, help="Año inicial.")
    parser.add_argument("--hasta", "--anio-hasta", dest="hasta", type=int, help="Año final.")
    parser.add_argument("--workers", type=int, default=4, help="Workers en paralelo (default: 4).")
    parser.add_argument("--pausa", type=float, default=1.0, help="Pausa entre modelos (s).")
    parser.add_argument("--sin-fotos", action="store_true")
    parser.add_argument("--sin-pdfs", action="store_true")
    parser.add_argument("--sin-csv", action="store_true", help="Escribe el log sin actualizar el CSV del catálogo.")
    parser.add_argument("--anios", nargs="+")
    parser.add_argument("--serve", action="store_true", help="Deja el flujo escuchando en Prefect.")
    args = parser.parse_args()

    params = {
        "anio_desde": args.desde,
        "anio_hasta": args.hasta,
        "max_workers": args.workers,
        "pausa_segundos": args.pausa,
        "descargar_fotos": not args.sin_fotos,
        "descargar_pdfs": not args.sin_pdfs,
        "actualizar_csv": not args.sin_csv,
    }
    if args.serve:
        scraper_mazda_flow.serve(name="scraper-mazda", parameters=params, limit=1)
    else:
        scraper_mazda_flow(**params, anios=args.anios)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
