import time
from pathlib import Path

from prefect.deployments import run_deployment
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

CARPETA_PDFS = Path(__file__).resolve().parent.parent / "data" / "docs"
DEPLOYMENT_NAME = "rag-chunking/chunking-manual"


def esperar_copia_completa(ruta: Path, espera_seg: float = 1.5) -> bool:
    """Espera hasta que el archivo deje de crecer para evitar leer PDFs a medio copiar."""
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


class PdfHandler(FileSystemEventHandler):
    def _lanzar(self, ruta_str: str) -> None:
        ruta = Path(ruta_str)
        if ruta.suffix.lower() != ".pdf":
            return
        print(f"[INFO] Nuevo PDF detectado: {ruta.name} (esperando fin de copia)")
        if esperar_copia_completa(ruta):
            print(f"[RUN] Lanzando Prefect para {ruta.name}")
            run_deployment(
                name=DEPLOYMENT_NAME,
                parameters={"pdf_path": str(ruta)},
                timeout=0,
            )
        else:
            print(f"[ERROR] No se pudo leer {ruta.name}")

    def on_created(self, event) -> None:
        if not event.is_directory:
            self._lanzar(event.src_path)

    def on_moved(self, event) -> None:
        if not event.is_directory:
            self._lanzar(event.dest_path)


def main() -> None:
    CARPETA_PDFS.mkdir(parents=True, exist_ok=True)
    observer = Observer()
    observer.schedule(PdfHandler(), str(CARPETA_PDFS), recursive=True)
    observer.start()
    print(f"[INFO] Vigilando PDFs en {CARPETA_PDFS}")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        observer.stop()
    observer.join()


if __name__ == "__main__":
    main()
