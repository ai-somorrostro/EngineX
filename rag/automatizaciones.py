#!/usr/bin/env python3
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYTHON = str(ROOT / ".venv" / "bin" / "python")
if not Path(PYTHON).exists():
    PYTHON = sys.executable

PROCESOS = [
    ("limpieza_imagenes", ["-m", "rag.limpieza_imagenes", "--serve"]),
    ("chunking_manual", ["-m", "rag.run_chunking", "--serve"]),
    ("actualizar_web", ["-m", "rag.actualizar_web", "--serve"]),
    ("indexar_manuales", ["-m", "rag.indexar_manuales", "--serve"]),
    ("scraper_mazda", ["-m", "rag.scrapers.scrapermazda", "--serve"]),
    ("kafka_to_postgres", ["-m", "rag.kafka_to_postgres"]),
    ("watch_docs", ["-m", "rag.watch_docs"]),
]


def detener():
    for _, args in PROCESOS:
        subprocess.run(["pkill", "-f", "--", args[1]], check=False)


def main():
    env = {**os.environ, "PREFECT_API_URL": os.environ.get("PREFECT_API_URL", "http://127.0.0.1:4200/api")}

    detener()
    if "--stop" in sys.argv:
        print("Procesos detenidos.")
        return
    time.sleep(1)

    for nombre, args in PROCESOS:
        log_path = Path(f"/tmp/{nombre}.log")
        with log_path.open("a", encoding="utf-8") as log:
            proc = subprocess.Popen(
                [PYTHON, *args],
                cwd=ROOT,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        print(f"{nombre}: PID {proc.pid} | log: {log_path}")


if __name__ == "__main__":
    main()
