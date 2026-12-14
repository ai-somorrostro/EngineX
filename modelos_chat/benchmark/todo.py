import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
RAIZ = BASE.parent.parent
PYTHON = RAIZ / ".venv" / "bin" / "python"
PY_BIN = str(PYTHON) if PYTHON.is_file() else sys.executable

GENERAR_PREGUNTAS = RAIZ / "modelos_embeding" / "benchmark" / "generar_preguntas.py"
EVALUAR_EMBEDDINGS = RAIZ / "modelos_embeding" / "benchmark" / "evaluar_embeddings.py"
BENCHMARK_CHAT = BASE / "benchmark.py"
LOG_FILE = BASE / "todo.log"


def pedir_cantidad() -> int:
    while True:
        bruto = input("¿Cuántas preguntas generar? [50]: ").strip()
        if not bruto:
            return 50
        if bruto.isdigit() and int(bruto) > 0:
            return int(bruto)
        print("Introduce un número entero positivo.")


def ejecutar_paso(titulo: str, script: Path, *, entrada: str | None = None) -> None:
    print(f"\n=== {titulo} ===", flush=True)
    subprocess.run(
        [PY_BIN, "-u", str(script)],
        input=entrada,
        text=True,
        check=True,
    )


def ejecutar_pipeline(cantidad: int) -> None:
    ejecutar_paso("1/3 Generando preguntas", GENERAR_PREGUNTAS, entrada=f"{cantidad}\n")

    # Al generar preguntas nuevas, reiniciamos los resultados previos del benchmark de chat
    for archivo in (BASE / "datos.csv", BASE / "tiempos_vram.json"):
        if archivo.exists():
            archivo.unlink()

    ejecutar_paso("2/3 Evaluando embeddings", EVALUAR_EMBEDDINGS)
    ejecutar_paso("3/3 Benchmark de modelos de chat", BENCHMARK_CHAT)

    print("\nTodo completado correctamente.", flush=True)


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "--worker":
        ejecutar_pipeline(int(sys.argv[2]))
        return

    cantidad = pedir_cantidad()
    with LOG_FILE.open("w", encoding="utf-8") as log_f:
        proc = subprocess.Popen(
            [PY_BIN, "-u", str(Path(__file__).resolve()), "--worker", str(cantidad)],
            stdin=subprocess.DEVNULL,
            stdout=log_f,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
        )

    print(f"Pipeline lanzado en segundo plano (PID {proc.pid}) con {cantidad} preguntas.")
    print(f"Log en vivo: tail -f {LOG_FILE}")


if __name__ == "__main__":
    main()
