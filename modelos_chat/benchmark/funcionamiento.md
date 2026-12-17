# Cómo funciona

## Configurar los modelos (`modelos.json`)

Añade los modelos en `/home/g6/EngineX/modelos_chat/benchmark/modelos.json` como una lista de objetos con `"alias"` (opcional), `"prioridad"` (opcional, entero: menor número se ejecuta antes) y `"urls"` (lista de URLs `.gguf`, útil para modelos divididos en varias partes) o `"url"` (una sola URL):

```json
[
  {
    "alias": "Qwen4-35B-A3B-UD-Q4_K_XL",
    "urls": [
      "https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/resolve/main/UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf?download=true",
      "https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/resolve/main/UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf?download=true"
    ]
  }
]
```

En cada fase (respuestas y evaluación), `benchmark.py`:
1. Descarga el modelo en `modelos/chat/` (si no estaba ya en disco).
2. Ejecuta la parte del benchmark correspondiente a ese modelo.
3. Detiene `llama-server` para liberar VRAM/RAM y borra el archivo descargado del disco.

### Pausa automática por VRAM, chatbot web y prioridad
- El proceso arranca con baja prioridad de CPU (`nice 10`) y cede la GPU a otros procesos: si la VRAM externa supera 4 GB (`BENCHMARK_VRAM_MAX_EXTERNA_GB`) o no hay suficiente VRAM libre para el modelo, descarga `llama-server`, espera (`BENCHMARK_VRAM_POLL_SEG`, 15s por defecto) y reanuda exactamente donde estaba cuando la VRAM baja.
- También expone un servidor de control en el puerto `11436` (`BENCHMARK_CONTROL_PORT`): cuando la API web del chatbot o videollamada recibe peticiones, el benchmark pausa la ejecución, libera `llama-server` (cargando el modelo del chatbot si la API corre en contenedor) y reanuda automáticamente cuando el usuario sale o tras expirar el tiempo de inactividad.
- El puerto de control escucha en la interfaz local de forma predeterminada. Si la API está en Docker, limita `BENCHMARK_CONTROL_HOST` a la IP del puente del host y configura el mismo `BENCHMARK_CONTROL_TOKEN` en el proceso del benchmark y en el `.env` de Compose. Usa este puerto solo en la red privada del host.

## Ejecutar el benchmark (`benchmark.py`)

```bash
/home/g6/EngineX/.venv/bin/python /home/g6/EngineX/modelos_chat/benchmark/benchmark.py
```

- Si quieres repetir el benchmark completo desde cero, borra antes `/home/g6/EngineX/modelos_chat/benchmark/datos.csv`:

```bash
rm /home/g6/EngineX/modelos_chat/benchmark/datos.csv
/home/g6/EngineX/.venv/bin/python /home/g6/EngineX/modelos_chat/benchmark/benchmark.py
```


- Se puede ejecutar todo a la vez con:
```bash
/home/g6/EngineX/.venv/bin/python /home/g6/EngineX/modelos_chat/benchmark/todo.py
```

