import hashlib
import threading
import time
from pathlib import Path

from prefect.deployments import run_deployment
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

ROOT = Path(__file__).resolve().parent.parent
CARPETA_PDFS = ROOT / "data" / "docs"
CSV_CATALOGO = (ROOT / "data" / "csv" / "mazda-catalogo.csv").resolve()
DEPLOYMENT_NAME = "rag-chunking/chunking-manual"
WEB_DEPLOYMENT_NAME = "web-actualizar-catalogo/actualizar-web"


def esperar_copia_completa(ruta: Path, espera_seg: float = 1.5) -> bool:
    """Espera hasta que el archivo deje de crecer para evitar leer ficheros a medio copiar."""
    tamano_anterior = -1
    for _ in range(20):
        if not ruta.exists():
            return False
        tamano_actual = ruta.stat().st_size
        if tamano_actual > 0 and tamano_actual == tamano_anterior:
            return True
        tamano_anterior = tamano_actual
        time.sleep(espera_seg)
    return ruta.exists() and ruta.stat().st_size > 0


def _lanzar_deployment(nombre: str, parametros: dict, etiqueta: str) -> bool:
    """Dispara un deployment de Prefect capturando errores para no detener el observador."""
    try:
        run_deployment(name=nombre, parameters=parametros, timeout=0)
        return True
    except Exception as err:
        print(f"[ERROR] No se pudo lanzar {nombre} para {etiqueta}: {err}")
        return False


class PdfHandler(FileSystemEventHandler):
    def _lanzar(self, ruta_str: str) -> None:
        ruta = Path(ruta_str)
        if ruta.suffix.lower() != ".pdf":
            return
        print(f"[INFO] Nuevo PDF detectado: {ruta.name} (esperando fin de copia)")
        if esperar_copia_completa(ruta):
            print(f"[RUN] Lanzando Prefect para {ruta.name}")
            _lanzar_deployment(DEPLOYMENT_NAME, {"pdf_path": str(ruta)}, ruta.name)
        else:
            print(f"[ERROR] No se pudo leer {ruta.name}")

    def on_created(self, event) -> None:
        if not event.is_directory:
            self._lanzar(event.src_path)

    def on_moved(self, event) -> None:
        if not event.is_directory:
            self._lanzar(event.dest_path)


class CsvCatalogoHandler(FileSystemEventHandler):
    """Vigila actualizaciones de `mazda-catalogo.csv` y dispara la sincronización web."""

    def __init__(self, objetivo: Path = CSV_CATALOGO) -> None:
        self.objetivo = objetivo.resolve()
        self._lock = threading.Lock()
        self._ultimo_hash: str | None = None

    def _lanzar(self, ruta_str: str) -> None:
        ruta = Path(ruta_str).resolve()
        if ruta != self.objetivo:
            return
        if not esperar_copia_completa(ruta, espera_seg=0.5):
            print(f"[ERROR] No se pudo leer {ruta.name}")
            return
        digest = hashlib.sha256(ruta.read_bytes()).hexdigest()
        with self._lock:
            if digest == self._ultimo_hash:
                return
            self._ultimo_hash = digest
        print(f"[RUN] Catálogo CSV actualizado ({ruta.name}), lanzando sincronización web")
        if not _lanzar_deployment(WEB_DEPLOYMENT_NAME, {"csv_path": str(ruta)}, ruta.name):
            with self._lock:
                self._ultimo_hash = None

    def on_created(self, event) -> None:
        if not event.is_directory:
            self._lanzar(event.src_path)

    def on_modified(self, event) -> None:
        if not event.is_directory:
            self._lanzar(event.src_path)

    def on_moved(self, event) -> None:
        if not event.is_directory:
            self._lanzar(event.dest_path)


def main() -> None:
    CARPETA_PDFS.mkdir(parents=True, exist_ok=True)
    CSV_CATALOGO.parent.mkdir(parents=True, exist_ok=True)
    observer = Observer()
    observer.schedule(PdfHandler(), str(CARPETA_PDFS), recursive=True)
    observer.schedule(CsvCatalogoHandler(), str(CSV_CATALOGO.parent), recursive=False)
    observer.start()
    print(f"[INFO] Vigilando PDFs en {CARPETA_PDFS}")
    print(f"[INFO] Vigilando catálogo en {CSV_CATALOGO}")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        observer.stop()
    observer.join()


if __name__ == "__main__":
    main()
