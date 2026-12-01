# Cómo funciona

## 1. Etiquetado manual (`clasificadorhumano.py`)

Sirve para crear/ampliar el dataset de referencia (`data/etiquetas.csv`):

```bash
python3 /home/g6/EngineX/modelos_decision/benchmark/clasificadorhumano.py
```

- Abre en el navegador: http://127.0.0.1:8765
- Pulsa **`S`** (`si`, imagen útil) o **`N`** (`no`, imagen irrelevante).

## 2. Benchmark de modelos (`benchmark.py`)

Evalúa `clef-flash`, `d1-2B` y `d1-Omni-2B` sobre las imágenes de `data/etiquetas.csv`:

```bash
/home/g6/EngineX/.venv/bin/python /home/g6/EngineX/modelos_decision/benchmark/benchmark.py
```

- Guarda las predicciones por imagen en `data/benchmark.csv`.
- Guarda VRAM, velocidad, tiempo y aciertos de cada modelo en `data/resultadosbenchmarks.csv`.
- Si quieres reevaluar desde cero, borra antes `data/benchmark.csv`.
