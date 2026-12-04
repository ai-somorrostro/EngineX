"""Flujo Prefect para actualizar la base de datos de la web desde mazda-catalogo.csv."""

import argparse
import subprocess
import sys
from pathlib import Path

from prefect import flow, get_run_logger, task

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "Web"
IMPORTADOR = WEB_DIR / "importar_datos.py"
CSV_CATALOGO = ROOT / "data" / "csv" / "mazda-catalogo.csv"


@task(name="importar-catalogo-web", retries=2, retry_delay_seconds=5)
def importar_catalogo_web(csv_path: str | None = None) -> str:
    """Ejecuta `Web/importar_datos.py` para sincronizar PostgreSQL con el CSV."""
    logger = get_run_logger()
    objetivo = Path(csv_path) if csv_path else CSV_CATALOGO
    if not objetivo.is_file():
        raise FileNotFoundError(f"No existe el catálogo CSV: {objetivo}")

    resultado = subprocess.run(
        [sys.executable, str(IMPORTADOR)],
        cwd=WEB_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    salida = resultado.stdout.strip()
    if salida:
        logger.info(salida)
    if resultado.returncode != 0:
        detalle = resultado.stderr.strip() or salida or f"código de salida {resultado.returncode}"
        raise RuntimeError(f"Error al importar el catálogo web: {detalle}")
    return salida


@flow(name="web-actualizar-catalogo")
def actualizar_web_flow(csv_path: str | None = None) -> str:
    """Actualiza la tabla `catalogo` de la web cuando cambia `mazda-catalogo.csv`."""
    logger = get_run_logger()
    logger.info(f"Sincronizando catálogo web desde {csv_path or CSV_CATALOGO}")
    return importar_catalogo_web(csv_path=csv_path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Flujo Prefect para actualizar los datos de la web.")
    parser.add_argument("--csv", type=Path, help="Ruta al CSV del catálogo (opcional).")
    parser.add_argument("--serve", action="store_true", help="Registra y deja el flujo escuchando en Prefect.")
    args = parser.parse_args()

    if args.serve:
        actualizar_web_flow.serve(name="actualizar-web", limit=1)
        return 0

    actualizar_web_flow(csv_path=str(args.csv) if args.csv else None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
