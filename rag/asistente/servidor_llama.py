"""Ciclo de vida del servidor llama-server local y llamadas HTTP compartidas."""

import atexit
import json
import os
import re
import signal
import subprocess
import time
from pathlib import Path
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from rag.infra.config import CUDART_DIR, LLAMA_DIR, LLAMA_URL, MODELO_LOCAL, RAIZ_PROYECTO

_llama_lock = Lock()
_llama_proc: subprocess.Popen | None = None
_llama_modelo_activo: str | None = None


def _resolver_ruta_modelo(modelo: str | None) -> Path:
    ruta = Path(modelo) if modelo else Path(MODELO_LOCAL)
    if ruta.is_file():
        return ruta
    candidato = RAIZ_PROYECTO / "modelos" / "chat" / str(modelo)
    return candidato if candidato.is_file() else Path(MODELO_LOCAL)


def _llama_saludable(timeout: float = 0.8) -> bool:
    try:
        with urlopen(f"{LLAMA_URL}/health", timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except (HTTPError, URLError, TimeoutError, OSError):
        return False


def _nombre_modelo_esperado(modelo: str | None) -> str:
    ruta = _resolver_ruta_modelo(modelo)
    return ruta.name or (Path(modelo).name if modelo else "")


def _normalizar_nombre_modelo(nombre: str) -> str:
    """Normaliza el nombre base GGUF ignorando el sufijo de fragmentos divididos."""
    return re.sub(r"-\d{5}-of-\d{5}(?=\.gguf$)", "", Path(nombre).name)


def _modelo_en_servidor(modelo: str | None, timeout: float = 0.8) -> bool:
    if modelo is None:
        return _llama_saludable(timeout=timeout)
    objetivo = _nombre_modelo_esperado(modelo)
    objetivo_norm = _normalizar_nombre_modelo(objetivo)
    try:
        with urlopen(f"{LLAMA_URL}/v1/models", timeout=timeout) as resp:
            datos = json.loads(resp.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, OSError, ValueError):
        return False

    candidatos: list[str] = []
    for item in datos.get("data") or []:
        if isinstance(item, dict):
            if item.get("id"):
                candidatos.append(str(item["id"]))
            for alias in item.get("aliases") or []:
                candidatos.append(str(alias))
    for item in datos.get("models") or []:
        if isinstance(item, dict):
            for clave in ("name", "model"):
                if item.get(clave):
                    candidatos.append(str(item[clave]))
    return any(
        objetivo in c or (objetivo_norm and _normalizar_nombre_modelo(c) == objetivo_norm)
        for c in candidatos
    )


def es_llama_remoto() -> bool:
    parsed = urlparse(LLAMA_URL)
    return (parsed.hostname or "127.0.0.1") not in {"127.0.0.1", "localhost", "::1", "0.0.0.0"}


def benchmark_control_url() -> str:
    env_url = os.getenv("BENCHMARK_CONTROL_URL", "").strip()
    if env_url:
        return env_url.rstrip("/")
    parsed = urlparse(LLAMA_URL)
    host = parsed.hostname or "127.0.0.1"
    if host == "0.0.0.0":
        host = "127.0.0.1"
    puerto = os.getenv("BENCHMARK_CONTROL_PORT", "11436").strip() or "11436"
    return f"http://{host}:{puerto}"


def _cabeceras_benchmark() -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    token = os.getenv("BENCHMARK_CONTROL_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def pausar_benchmark(
    modelo: str | None = None,
    *,
    ttl: float = 150.0,
    esperar: bool = True,
    timeout: float = 45.0,
) -> dict | None:
    """Solicita pausar el benchmark local si está corriendo para ceder la GPU al chatbot."""
    if os.getenv("ENGINEX_BENCHMARK_PROCESS") == "1":
        return None
    payload = {
        "ttl": ttl,
        "cargar_chatbot": es_llama_remoto(),
        "modelo": _nombre_modelo_esperado(modelo),
        "esperar": esperar,
    }
    req = Request(
        f"{benchmark_control_url()}/pausar",
        data=json.dumps(payload).encode("utf-8"),
        headers=_cabeceras_benchmark(),
        method="POST",
    )
    req_timeout = max(2.0, timeout) if esperar else 1.0
    try:
        with urlopen(req, timeout=req_timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, OSError, ValueError):
        return None


def reanudar_benchmark(timeout: float = 2.0) -> bool:
    """Notifica al benchmark que el chatbot dejó de usar la GPU."""
    if os.getenv("ENGINEX_BENCHMARK_PROCESS") == "1":
        return False
    req = Request(
        f"{benchmark_control_url()}/reanudar",
        data=b"{}",
        headers=_cabeceras_benchmark(),
        method="POST",
    )
    try:
        with urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except (HTTPError, URLError, TimeoutError, OSError):
        return False


def llama_pid() -> int | None:
    """Devuelve el PID del proceso llama-server activo, o None si no hay ninguno."""
    with _llama_lock:
        if _llama_proc is not None and _llama_proc.poll() is None:
            return _llama_proc.pid
        return None


def llama_activo(timeout: float = 0.5, modelo: str | None = None) -> bool:
    """Indica si hay un servidor llama-server propio o externo respondiendo."""
    if modelo is None:
        return llama_pid() is not None or _llama_saludable(timeout=timeout)
    if llama_pid() is not None:
        return bool(
            _llama_modelo_activo
            and _normalizar_nombre_modelo(_llama_modelo_activo) == _normalizar_nombre_modelo(_nombre_modelo_esperado(modelo))
        )
    return _modelo_en_servidor(modelo, timeout=timeout)


def parar_llama() -> None:
    """Detiene el proceso llama-server autogestionado para liberar VRAM y RAM."""
    global _llama_proc, _llama_modelo_activo
    with _llama_lock:
        proc = _llama_proc
        _llama_proc = None
        _llama_modelo_activo = None
    if proc and proc.poll() is None:
        for sig, espera in ((signal.SIGTERM, 5), (signal.SIGKILL, 2)):
            try:
                os.killpg(proc.pid, sig)
            except ProcessLookupError:
                break
            try:
                proc.wait(timeout=espera)
                break
            except subprocess.TimeoutExpired:
                continue


atexit.register(parar_llama)


def _iniciar_llama(
    modelo: str = MODELO_LOCAL,
    *,
    esperar: bool = True,
    timeout: float = 120.0,
    reasoning_budget: int | None = None,
) -> None:
    global _llama_proc, _llama_modelo_activo
    if es_llama_remoto():
        pausa = pausar_benchmark(modelo, esperar=esperar, timeout=min(timeout, 60.0))
        if pausa is not None:
            if not esperar:
                return
            limite = time.monotonic() + timeout
            while time.monotonic() < limite:
                if _modelo_en_servidor(modelo, timeout=1.0):
                    return
                time.sleep(0.4)
            raise TimeoutError(f"llama-server externo no cargó { _nombre_modelo_esperado(modelo) } en {timeout:.0f}s.")
        if _llama_saludable(timeout=1.0):
            return
        raise ConnectionError(f"El servidor llama-server externo no responde en {LLAMA_URL}")

    pausar_benchmark(modelo, esperar=True, timeout=min(timeout, 45.0))

    ruta_modelo = _resolver_ruta_modelo(modelo)
    if not ruta_modelo.is_file():
        if _llama_saludable(timeout=0.8):
            return
        raise FileNotFoundError(f"No se encontró el modelo GGUF en {ruta_modelo}")

    with _llama_lock:
        if _llama_proc is not None and _llama_proc.poll() is None and _llama_modelo_activo == str(ruta_modelo):
            proc = _llama_proc
        else:
            if _llama_proc is not None and _llama_proc.poll() is None:
                parar_llama()
            elif _llama_saludable(timeout=0.5):
                try:
                    with urlopen(f"{LLAMA_URL}/v1/models", timeout=1.0) as resp:
                        modelos = [m.get("id", "") for m in json.loads(resp.read().decode()).get("data", [])]
                    if any(ruta_modelo.name in m for m in modelos):
                        return
                except (HTTPError, URLError, TimeoutError, OSError, ValueError):
                    return
                raise RuntimeError(f"El puerto {LLAMA_URL} ya está ocupado por otro modelo: {modelos}")

            llama_bin = LLAMA_DIR / "llama-server"
            if not llama_bin.is_file():
                raise FileNotFoundError(f"No se encontró llama-server en {llama_bin}")

            parsed = urlparse(LLAMA_URL)
            host_bind = os.getenv("LLAMA_BIND_HOST") or (
                "0.0.0.0" if parsed.hostname in (None, "127.0.0.1", "localhost") else parsed.hostname
            )
            cmd = [
                str(llama_bin), "--model", str(ruta_modelo),
                "--host", host_bind,
                "--port", str(parsed.port or 11435),
                "--ctx-size", os.getenv("LLAMA_CTX_SIZE", "8192"),
                "--parallel", "1", "--flash-attn", "auto", "--load-mode", "none", "--no-webui",
            ]
            if reasoning_budget is not None:
                cmd.extend(["--reasoning-budget", str(reasoning_budget)])
            elif ruta_modelo.name.startswith(("qwen3.8", "Qwen4")):
                cmd.extend(["--reasoning-budget", "0"])
            if ruta_modelo.name.startswith(("qwen3.8", "Qwen4")):
                mmproj_auto = ruta_modelo.with_name(f"{ruta_modelo.stem}-mmproj.gguf")
                mmproj = Path(os.getenv("LLAMA_MMPROJ_PATH", str(mmproj_auto)))
                if not mmproj.is_file():
                    mmproj = mmproj_auto
                if mmproj.is_file():
                    cmd.extend(["--mmproj", str(mmproj)])

            ld_prev = os.environ.get("LD_LIBRARY_PATH", "")
            env = {
                **os.environ,
                "LD_LIBRARY_PATH": f"{LLAMA_DIR}:{CUDART_DIR}:{ld_prev}" if ld_prev else f"{LLAMA_DIR}:{CUDART_DIR}",
            }
            _llama_proc = subprocess.Popen(
                cmd, cwd=str(LLAMA_DIR), env=env,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
            )
            _llama_modelo_activo = str(ruta_modelo)
            proc = _llama_proc

    if not esperar:
        return
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        if proc.poll() is not None:
            raise RuntimeError(f"llama-server terminó al arrancar (código {proc.returncode}).")
        if _llama_saludable(timeout=1.0):
            return
        time.sleep(0.5)
    raise TimeoutError(f"llama-server no respondió en {timeout:.0f}s.")


def _convertir_mensajes_openai(mensajes: list[dict]) -> list[dict]:
    convertidos = []
    for msg in mensajes:
        imgs = msg.get("images") or []
        if not imgs:
            convertidos.append({"role": msg["role"], "content": msg.get("content", "")})
            continue
        partes = [{"type": "text", "text": msg.get("content", "")}]
        for img in imgs:
            url = img if img.startswith("data:") else f"data:image/jpeg;base64,{img}"
            partes.append({"type": "image_url", "image_url": {"url": url}})
        convertidos.append({"role": msg["role"], "content": partes})
    return convertidos


def _abrir_peticion_llama(modelo, mensajes, *, formato=None, temperature=0, num_predict=350, stream=False, timeout=90):
    _iniciar_llama(modelo, esperar=True, timeout=120.0)
    cuerpo = {
        "messages": _convertir_mensajes_openai(mensajes),
        "temperature": temperature,
        "max_tokens": num_predict,
    }
    if stream:
        cuerpo["stream"] = True
        cuerpo["stream_options"] = {"include_usage": True}
    if formato is not None:
        # Las respuestas REST esperan JSON; reservar la salida para ese JSON
        # evita que el razonamiento consuma toda la cuota de generación.
        if not stream:
            cuerpo["chat_template_kwargs"] = {"enable_thinking": False}
            cuerpo["thinking_budget_tokens"] = 0
        cuerpo["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "respuesta", "strict": True, "schema": formato},
        }
    req = Request(
        f"{LLAMA_URL}/v1/chat/completions",
        data=json.dumps(cuerpo).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    return urlopen(req, timeout=timeout)


def llamar_llm(modelo, mensajes, *, formato=None, temperature=0, num_predict=350, timeout=90):
    """Envía mensajes a llama-server y devuelve el texto generado."""
    with _abrir_peticion_llama(
        modelo, mensajes, formato=formato, temperature=temperature, num_predict=num_predict, stream=False, timeout=timeout,
    ) as resp:
        datos = json.loads(resp.read().decode("utf-8"))
    return (datos["choices"][0]["message"].get("content") or "").strip()


def llamar_llm_con_metricas(modelo, mensajes, *, formato=None, temperature=0, num_predict=350, timeout=90):
    """Llama a llama-server en streaming y devuelve (texto, {ttft_s, tokens_por_seg, tokens_generados})."""
    t_inicio = time.monotonic()
    t_primer_token = t_primer_contenido = None
    partes: list[str] = []
    timings: dict = {}
    usage: dict = {}

    with _abrir_peticion_llama(
        modelo, mensajes, formato=formato, temperature=temperature, num_predict=num_predict, stream=True, timeout=timeout,
    ) as resp:
        for raw_line in resp:
            linea = raw_line.decode("utf-8", errors="replace").strip()
            if not linea.startswith("data:") or (payload := linea[5:].strip()) == "[DONE]":
                if linea.startswith("data:") and linea[5:].strip() == "[DONE]":
                    break
                continue
            try:
                evento = json.loads(payload)
            except ValueError:
                continue
            timings = evento.get("timings") if isinstance(evento.get("timings"), dict) else timings
            usage = evento.get("usage") if isinstance(evento.get("usage"), dict) else usage
            delta = ((evento.get("choices") or [{}])[0].get("delta")) or {}
            contenido = delta.get("content") or ""
            ahora = time.monotonic()
            if t_primer_token is None and (delta.get("reasoning_content") or contenido):
                t_primer_token = ahora
            if t_primer_contenido is None and contenido:
                t_primer_contenido = ahora
            if contenido:
                partes.append(contenido)

    t_fin = time.monotonic()
    ttft_s = (t_primer_contenido or t_primer_token or t_fin) - t_inicio
    tokens_gen = timings.get("predicted_n") or usage.get("completion_tokens")
    tps = timings.get("predicted_per_second")
    if tps is None and tokens_gen and t_primer_token is not None and t_fin > t_primer_token:
        tps = tokens_gen / (t_fin - t_primer_token)

    return "".join(partes).strip(), {
        "ttft_s": float(ttft_s),
        "tokens_por_seg": float(tps) if tps is not None else None,
        "tokens_generados": int(tokens_gen) if tokens_gen is not None else None,
    }


llamar_ollama = llamar_llm


def precargar_modelo(modelo: str = MODELO_LOCAL, *, timeout: int = 120, reasoning_budget: int | None = None):
    """Arranca llama-server bajo demanda y espera a que el modelo esté listo."""
    _iniciar_llama(modelo, esperar=True, timeout=float(timeout), reasoning_budget=reasoning_budget)


def descargar_modelo(_modelo: str = MODELO_LOCAL, **_kwargs):
    """Detiene llama-server inmediatamente para liberar VRAM y RAM."""
    parar_llama()
    reanudar_benchmark()
