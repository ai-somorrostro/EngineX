import csv
import hmac
import ipaddress
import json
import os
import random
import re
import signal
import string
import subprocess
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass
from http.client import HTTPException as HTTPClientException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Iterator
from urllib.error import URLError
from urllib.parse import unquote, urlparse

import requests

BASE = Path(__file__).resolve().parent
RAIZ = BASE.parent.parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from rag.asistente.servidor_llama import llama_activo
from rag.infra.config import MODELO_LOCAL
from rag.retrieval_chat import llama_pid, llamar_llm_con_metricas, parar_llama, precargar_modelo

CSV_ORIGEN = RAIZ / "modelos_embeding" / "benchmark" / "datos.csv"
CSV_LOCAL = BASE / "datos.csv"
RES_CSV = BASE / "resultados.csv"
STATS_JSON = BASE / "tiempos_vram.json"
MODELOS_JSON = BASE / "modelos.json"
CHAT_DIR = RAIZ / "modelos" / "chat"
COLS_BASE = ["marca", "modelo", "anio", "texto", "pregunta", "numero_chunk"]
VRAM_MAX_EXTERNA_GB = float(os.getenv("BENCHMARK_VRAM_MAX_EXTERNA_GB", "4.0"))
VRAM_MIN_LIBRE_CRITICA_GB = float(os.getenv("BENCHMARK_VRAM_MIN_LIBRE_GB", "1.5"))
VRAM_POLL_SEG = int(os.getenv("BENCHMARK_VRAM_POLL_SEG", "15"))
CONTROL_HOST = os.getenv("BENCHMARK_CONTROL_HOST", "127.0.0.1")
CONTROL_TOKEN = os.getenv("BENCHMARK_CONTROL_TOKEN", "").strip()
CONTROL_PORT = int(os.getenv("BENCHMARK_CONTROL_PORT", "11436"))
WEB_PAUSA_DEFECTO_S = float(os.getenv("BENCHMARK_WEB_PAUSA_SEG", "150"))

_estado_lock = Lock()
_llama_ctrl_lock = Lock()
_web_ctrl_lock = Lock()
_pausa_web_hasta = 0.0
_pausa_solicitada = Event()
_pausa_liberada = Event()
_pausa_liberada.set()
_benchmark_en_pausa = Event()
_benchmark_en_pausa.set()
_benchmark_llama_activo = False
_chatbot_llama_gestionado = False
_interrumpido_por_pausa = False
_modelo_benchmark_actual: str | None = None


@dataclass(frozen=True)
class ModeloSpec:
    alias: str
    urls: tuple[str, ...]
    rutas: tuple[Path, ...]
    prioridad: int = 100

    @property
    def ruta_principal(self) -> Path:
        return self.rutas[0]


def esquema_ranking(etiquetas: list[str]) -> dict:
    n = len(etiquetas)
    return {
        "type": "object",
        "properties": {
            "evaluaciones": {
                "type": "array",
                "minItems": n,
                "maxItems": n,
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string", "enum": etiquetas},
                        "respuesta": {"type": "integer", "enum": [0, 1, 2]},
                        "ranking": {"type": "integer", "minimum": 1, "maximum": n},
                    },
                    "required": ["id", "respuesta", "ranking"],
                },
            }
        },
        "required": ["evaluaciones"],
    }


def _ruta_desde_url(url: str, origen: str) -> Path:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"URL inválida en {origen}: {url!r}")
    nombre_archivo = Path(unquote(parsed.path)).name
    if not nombre_archivo:
        raise ValueError(f"No se pudo deducir el nombre de archivo en {origen}: {url!r}")
    if not nombre_archivo.endswith(".gguf"):
        nombre_archivo = f"{nombre_archivo}.gguf"
    return CHAT_DIR / nombre_archivo


def cargar_modelos() -> list[ModeloSpec]:
    if not MODELOS_JSON.is_file():
        ejemplo = [
            {
                "alias": "Qwen4-35B-A3B-UD-Q4_K_XL",
                "urls": [
                    "https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/resolve/main/UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf?download=true",
                    "https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/resolve/main/UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf?download=true",
                ],
            }
        ]
        MODELOS_JSON.write_text(json.dumps(ejemplo, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        raise SystemExit(f"Se ha creado {MODELOS_JSON}. Configura los modelos y vuelve a ejecutar.")

    try:
        datos = json.loads(MODELOS_JSON.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ValueError(f"JSON inválido en {MODELOS_JSON}: {exc}") from exc

    if not isinstance(datos, list) or not datos:
        raise SystemExit(f"{MODELOS_JSON} debe contener una lista JSON no vacía de modelos.")

    modelos: list[ModeloSpec] = []
    aliases_vistos: set[str] = set()
    for idx, item in enumerate(datos, 1):
        origen = f"{MODELOS_JSON} (elemento {idx})"
        if isinstance(item, str):
            alias_bruto = ""
            urls_raw = [item]
        elif isinstance(item, dict):
            alias_bruto = str(item.get("alias") or "").strip()
            if "urls" in item:
                urls_raw = item["urls"]
            elif "url" in item:
                urls_raw = [item["url"]]
            else:
                raise ValueError(f"Falta 'urls' o 'url' en {origen}")
        else:
            raise ValueError(f"Entrada inválida en {origen}: se esperaba objeto o string")

        if not isinstance(urls_raw, list) or not urls_raw or not all(isinstance(u, str) and u.strip() for u in urls_raw):
            raise ValueError(f"'urls' debe ser una lista no vacía de URLs en {origen}")

        urls = tuple(u.strip() for u in urls_raw)
        rutas = tuple(_ruta_desde_url(u, origen) for u in urls)
        alias = alias_bruto or re.sub(r"-\d{5}-of-\d{5}$", "", rutas[0].stem)
        prioridad = 100
        if isinstance(item, dict) and item.get("prioridad") is not None:
            try:
                prioridad = int(item["prioridad"])
            except (TypeError, ValueError) as exc:
                raise ValueError(f"'prioridad' debe ser un entero en {origen}") from exc
        if alias in aliases_vistos:
            raise ValueError(f"Alias duplicado {alias!r} en {origen}")
        aliases_vistos.add(alias)
        modelos.append(ModeloSpec(alias=alias, urls=urls, rutas=rutas, prioridad=prioridad))

    return [m for _, m in sorted(enumerate(modelos), key=lambda par: (par[1].prioridad, par[0]))]


def descargar_gguf(url: str, destino: Path) -> bool:
    """Descarga el GGUF en `destino` si no existe. Devuelve True si se descargó ahora."""
    if destino.is_file():
        print(f"[Descarga] Usando modelo ya existente en disco: {destino.name}")
        return False

    CHAT_DIR.mkdir(parents=True, exist_ok=True)
    temporal = destino.with_name(f"{destino.name}.part")
    temporal.unlink(missing_ok=True)

    headers: dict[str, str] = {}
    hf_token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN")
    if hf_token and "huggingface.co" in (urlparse(url).hostname or ""):
        headers["Authorization"] = f"Bearer {hf_token}"

    print(f"[Descarga] Descargando {destino.name} desde {url}...")
    t_ini = time.monotonic()
    try:
        with requests.get(url, headers=headers, stream=True, allow_redirects=True, timeout=(30, 300)) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("Content-Length") or 0)
            descargado = 0
            ultimo_pct = -1
            siguiente_mb = 500

            with temporal.open("wb") as f:
                for chunk in resp.iter_content(chunk_size=1024 * 1024):
                    if not chunk:
                        continue
                    f.write(chunk)
                    descargado += len(chunk)
                    if _chatbot_llama_gestionado and not _pausa_web_activa():
                        _cerrar_chatbot_si_gestionado()
                    if total > 0:
                        pct = int(descargado * 100 / total)
                        if pct >= ultimo_pct + 5 or pct == 100:
                            ultimo_pct = pct
                            mb = descargado / (1024 * 1024)
                            tot_mb = total / (1024 * 1024)
                            print(f"  {destino.name}: {pct}% ({mb:.0f}/{tot_mb:.0f} MiB)", flush=True)
                    else:
                        mb = descargado / (1024 * 1024)
                        if mb >= siguiente_mb:
                            siguiente_mb += 500
                            print(f"  {destino.name}: {mb:.0f} MiB descargados", flush=True)

        if total > 0 and descargado != total:
            raise IOError(f"Descarga incompleta de {destino.name}: {descargado}/{total} bytes")

        temporal.replace(destino)
        dur = time.monotonic() - t_ini
        print(f"[Descarga] {destino.name} listo en {dur:.1f}s ({descargado / (1024 ** 3):.2f} GiB)")
        return True
    except BaseException:
        temporal.unlink(missing_ok=True)
        raise


@contextmanager
def modelo_en_disco(spec: ModeloSpec) -> Iterator[Path]:
    """Descarga todas las partes del modelo y borra al salir solo las descargadas en esta sesión."""
    descargadas: list[Path] = []
    try:
        for url, ruta in zip(spec.urls, spec.rutas):
            if descargar_gguf(url, ruta):
                descargadas.append(ruta)
        yield spec.ruta_principal
    finally:
        for ruta in descargadas:
            ruta.unlink(missing_ok=True)
            print(f"[Limpieza] Modelo eliminado de disco: {ruta.name}")


def cargar_o_inicializar_csv() -> tuple[list[str], list[dict[str, str]]]:
    if CSV_LOCAL.is_file() and CSV_LOCAL.stat().st_size > 0:
        with CSV_LOCAL.open("r", newline="", encoding="utf-8") as f:
            raw = list(csv.reader(f, skipinitialspace=True))
        if raw:
            cols = [c.strip() for c in raw[0]]
            filas = [{c: v.strip() for c, v in zip(cols, r)} for r in raw[1:]]
            return cols, filas

    with CSV_ORIGEN.open("r", newline="", encoding="utf-8") as f:
        raw = list(csv.reader(f, skipinitialspace=True))
    cols_orig = [c.strip() for c in raw[0]]
    filas = [
        {c: dict(zip(cols_orig, r)).get(c, "").strip() for c in COLS_BASE}
        for r in raw[1:]
    ]
    guardar_csv(COLS_BASE, filas)
    return list(COLS_BASE), filas


def guardar_csv(cols: list[str], filas: list[dict[str, str]]) -> None:
    tmp = CSV_LOCAL.with_suffix(".csv.tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(filas)
    tmp.replace(CSV_LOCAL)


def vram_info_gb() -> tuple[float, float, float] | None:
    """Devuelve (usada_gb, libre_gb, total_gb) de la GPU 0, o None si no está disponible."""
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.used,memory.free,memory.total", "--format=csv,noheader,nounits"],
            text=True,
        )
        partes = [int(p.strip()) / 1024 for p in out.strip().splitlines()[0].split(",")]
        return partes[0], partes[1], partes[2]
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def vram_nvidia_smi() -> float | None:
    info = vram_info_gb()
    return info[0] if info is not None else None


def vram_proceso(pid: int | None, vram_base: float | None) -> float | None:
    """Devuelve la VRAM en GB usada solo por el proceso llama-server (o delta sobre vram_base)."""
    if pid is not None:
        try:
            out = subprocess.check_output(
                ["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"],
                text=True,
            )
            for linea in out.strip().splitlines():
                partes = [p.strip() for p in linea.split(",")]
                if len(partes) == 2 and partes[0].isdigit() and int(partes[0]) == pid:
                    return int(partes[1]) / 1024
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    vram_total = vram_nvidia_smi()
    if vram_total is not None and vram_base is not None:
        return max(0.0, vram_total - vram_base)
    return vram_total


def vram_externa_gb(pid_llama: int | None) -> tuple[float, float, float] | None:
    """Devuelve (vram_externa_gb, vram_libre_gb, vram_total_gb) descontando nuestro llama-server."""
    info = vram_info_gb()
    if info is None:
        return None
    usada_gb, libre_gb, total_gb = info
    propia_gb = vram_proceso(pid_llama, 0.0) if pid_llama is not None else 0.0
    if propia_gb is None:
        propia_gb = 0.0
    return max(0.0, usada_gb - propia_gb), libre_gb, total_gb


def vram_necesaria_modelo_gb(rutas: tuple[Path, ...], total_gb: float) -> float:
    """Estima la VRAM mínima libre necesaria para cargar el modelo GGUF."""
    tam_gb = sum(r.stat().st_size for r in rutas if r.is_file()) / (1024 ** 3)
    return min(tam_gb + 2.0, total_gb * 0.92)


def vram_saturada(pid_llama: int | None, *, min_libre_gb: float = 0.0) -> tuple[bool, str]:
    """Indica si hay demasiada VRAM externa ocupada o poca VRAM libre."""
    estado = vram_externa_gb(pid_llama)
    if estado is None:
        return False, ""
    externa_gb, libre_gb, _ = estado
    if externa_gb > VRAM_MAX_EXTERNA_GB:
        return True, f"VRAM externa={externa_gb:.1f} GB > {VRAM_MAX_EXTERNA_GB:.1f} GB (libre={libre_gb:.1f} GB)"
    umbral_libre = max(VRAM_MIN_LIBRE_CRITICA_GB, min_libre_gb)
    if libre_gb < umbral_libre:
        return True, f"VRAM libre={libre_gb:.1f} GB < {umbral_libre:.1f} GB"
    return False, ""


def _pausa_web_activa() -> bool:
    with _estado_lock:
        if time.monotonic() < _pausa_web_hasta:
            return True
        _pausa_solicitada.clear()
        return False


def _estado_control() -> dict:
    with _estado_lock:
        restante = max(0.0, _pausa_web_hasta - time.monotonic())
        modelo_bench = _modelo_benchmark_actual
        bench_llama = _benchmark_llama_activo
        chat_llama = _chatbot_llama_gestionado
    return {
        "activo": True,
        "pausado": _benchmark_en_pausa.is_set(),
        "pausa_web": restante > 0.0,
        "modelo_benchmark": modelo_bench,
        "llama_benchmark_activo": bench_llama,
        "modelo_chat_activo": chat_llama,
        "segundos_restantes": round(restante, 1),
    }


def _cerrar_chatbot_si_gestionado() -> None:
    global _chatbot_llama_gestionado
    with _llama_ctrl_lock:
        if _chatbot_llama_gestionado:
            parar_llama()
            _chatbot_llama_gestionado = False
            print("[Reanudando] Modelo del chatbot web descargado.", flush=True)


def _liberar_llama_benchmark(*, interrumpir: bool = False) -> None:
    global _benchmark_llama_activo, _interrumpido_por_pausa
    with _llama_ctrl_lock:
        if _benchmark_llama_activo:
            if interrumpir:
                _interrumpido_por_pausa = True
            parar_llama()
            _benchmark_llama_activo = False
        _benchmark_en_pausa.set()


def _solicitar_pausa_web(
    ttl: float = WEB_PAUSA_DEFECTO_S,
    *,
    cargar_chatbot: bool = False,
    modelo_chat: str = "",
    esperar: bool = True,
) -> dict:
    global _pausa_web_hasta, _chatbot_llama_gestionado
    ttl = max(10.0, min(float(ttl), 600.0))
    ya_activa = _pausa_web_activa()
    with _estado_lock:
        _pausa_web_hasta = max(_pausa_web_hasta, time.monotonic() + ttl)
        _pausa_solicitada.set()
        _pausa_liberada.clear()
    if not ya_activa:
        print(f"[Pausa Web] Solicitud recibida del chatbot web (lease {ttl:.0f}s).", flush=True)

    if esperar:
        if not _benchmark_en_pausa.wait(timeout=3.0):
            _liberar_llama_benchmark(interrumpir=True)
            _benchmark_en_pausa.wait(timeout=10.0)

        if cargar_chatbot and _pausa_web_activa():
            objetivo = modelo_chat or MODELO_LOCAL
            with _web_ctrl_lock:
                if _pausa_web_activa() and not llama_activo(timeout=0.8, modelo=objetivo):
                    with _llama_ctrl_lock:
                        if not _benchmark_llama_activo and _pausa_web_activa():
                            try:
                                print(f"[Pausa Web] Cargando modelo del chatbot ({Path(objetivo).name})...", flush=True)
                                precargar_modelo(objetivo)
                                _chatbot_llama_gestionado = True
                            except (OSError, TimeoutError, RuntimeError) as exc:
                                print(f"[Pausa Web] Error cargando chatbot ({objetivo}): {exc}", flush=True)

    return _estado_control()


def _liberar_pausa_web() -> dict:
    global _pausa_web_hasta
    with _estado_lock:
        estaba_pausado = _pausa_web_hasta > 0.0
        _pausa_web_hasta = 0.0
        _pausa_solicitada.clear()
    _cerrar_chatbot_si_gestionado()
    _pausa_liberada.set()
    if estaba_pausado:
        print("[Reanudando] El chatbot web liberó la GPU.", flush=True)
    return _estado_control()


class _ControlBenchmarkHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return

    def _responder_json(self, estado: int, payload: dict) -> None:
        cuerpo = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(estado)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def _leer_json(self) -> dict:
        tam = int(self.headers.get("Content-Length") or 0)
        if tam <= 0:
            return {}
        try:
            return json.loads(self.rfile.read(min(tam, 65536)).decode("utf-8"))
        except ValueError:
            return {}

    def _autorizar(self) -> bool:
        if not CONTROL_TOKEN:
            return ipaddress.ip_address(self.client_address[0]).is_loopback
        recibido = self.headers.get("Authorization", "").encode("utf-8")
        esperado = f"Bearer {CONTROL_TOKEN}".encode("utf-8")
        return hmac.compare_digest(recibido, esperado)

    def do_GET(self) -> None:
        if not self._autorizar():
            self._responder_json(401, {"error": "No autorizado"})
            return
        if self.path.rstrip("/") == "/estado":
            self._responder_json(200, _estado_control())
            return
        self._responder_json(404, {"error": "No encontrado"})

    def do_POST(self) -> None:
        if not self._autorizar():
            self._responder_json(401, {"error": "No autorizado"})
            return
        ruta = self.path.rstrip("/")
        if ruta == "/pausar":
            datos = self._leer_json()
            estado = _solicitar_pausa_web(
                ttl=float(datos.get("ttl") or WEB_PAUSA_DEFECTO_S),
                cargar_chatbot=bool(datos.get("cargar_chatbot", False)),
                modelo_chat=str(datos.get("modelo") or ""),
                esperar=bool(datos.get("esperar", True)),
            )
            self._responder_json(200, estado)
            return
        if ruta == "/reanudar":
            self._responder_json(200, _liberar_pausa_web())
            return
        self._responder_json(404, {"error": "No encontrado"})


class _ControlServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def _iniciar_servidor_control() -> _ControlServer | None:
    if CONTROL_HOST not in {"127.0.0.1", "localhost"} and not CONTROL_TOKEN:
        print("[Aviso] El control del benchmark fuera de loopback requiere BENCHMARK_CONTROL_TOKEN.", flush=True)
        return None
    try:
        servidor = _ControlServer((CONTROL_HOST, CONTROL_PORT), _ControlBenchmarkHandler)
    except OSError as exc:
        print(f"[Aviso] No se pudo abrir el puerto de control {CONTROL_HOST}:{CONTROL_PORT}: {exc}", flush=True)
        return None
    Thread(target=servidor.serve_forever, daemon=True).start()
    print(f"[Control] Escuchando peticiones de pausa en {CONTROL_HOST}:{CONTROL_PORT}", flush=True)
    return servidor


def esperar_vram_disponible(motivo: str, *, min_libre_gb: float = 0.0) -> float:
    """Pausa el benchmark mientras el chatbot web esté activo o la GPU tenga VRAM ocupada."""
    pausa_web = _pausa_web_activa()
    if not pausa_web:
        _cerrar_chatbot_si_gestionado()
    saturada, detalle = vram_saturada(None, min_libre_gb=min_libre_gb)
    if not pausa_web and not saturada:
        return 0.0

    t_ini = time.monotonic()
    if pausa_web:
        print(f"[Pausa Web] {motivo}: chatbot web activo. Esperando a que termine...", flush=True)
    else:
        print(f"[Pausa VRAM] {motivo}: {detalle}. Esperando a que baje la VRAM...", flush=True)
    ultimo_aviso = t_ini
    en_pausa_web = pausa_web
    while True:
        if _pausa_web_activa():
            en_pausa_web = True
            _pausa_liberada.wait(timeout=1.0)
            ahora = time.monotonic()
            if ahora - ultimo_aviso >= 300:
                print(f"[Pausa Web] Sigue esperando al chatbot ({ahora - t_ini:.0f}s)...", flush=True)
                ultimo_aviso = ahora
            continue
        if en_pausa_web:
            _cerrar_chatbot_si_gestionado()
            en_pausa_web = False
        saturada, detalle = vram_saturada(None, min_libre_gb=min_libre_gb)
        if not saturada:
            esperado = time.monotonic() - t_ini
            print(f"[Reanudando] Disponible tras {esperado:.0f}s.", flush=True)
            return esperado
        _pausa_liberada.wait(timeout=VRAM_POLL_SEG)
        ahora = time.monotonic()
        if ahora - ultimo_aviso >= 300:
            print(f"[Pausa VRAM] Sigue esperando ({ahora - t_ini:.0f}s): {detalle}", flush=True)
            ultimo_aviso = ahora


def _cargar_llama_benchmark(ruta: Path) -> int | None:
    global _benchmark_llama_activo, _interrumpido_por_pausa
    with _llama_ctrl_lock:
        if _pausa_web_activa():
            _benchmark_llama_activo = False
            _benchmark_en_pausa.set()
            return None
        _benchmark_en_pausa.clear()
        try:
            precargar_modelo(str(ruta))
            _benchmark_llama_activo = True
            _interrumpido_por_pausa = False
            return llama_pid()
        except BaseException:
            _benchmark_llama_activo = False
            _benchmark_en_pausa.set()
            raise


def pausar_si_vram_saturada(
    ruta: Path,
    pid_llama: int | None,
    min_libre_gb: float,
    motivo: str,
) -> tuple[int | None, float]:
    """Si el chatbot web solicita pausa o la VRAM está saturada, libera llama-server, espera y recarga."""
    pausa_web = _pausa_web_activa()
    saturada, detalle = vram_saturada(pid_llama, min_libre_gb=0.0)
    if not pausa_web and not saturada and _benchmark_llama_activo:
        return pid_llama, 0.0

    if pausa_web:
        print(f"[Pausa Web] {motivo}: chatbot web activo. Liberando llama-server...", flush=True)
    elif not _benchmark_llama_activo:
        print(f"[Pausa Web] {motivo}: esperando para recargar modelo del benchmark...", flush=True)
    else:
        print(f"[Pausa VRAM] {motivo}: {detalle}. Liberando llama-server...", flush=True)

    _liberar_llama_benchmark(interrumpir=False)
    t_ini = time.monotonic()
    while True:
        esperar_vram_disponible(motivo, min_libre_gb=min_libre_gb)
        nuevo_pid = _cargar_llama_benchmark(ruta)
        if nuevo_pid is not None or not _pausa_web_activa():
            return nuevo_pid, time.monotonic() - t_ini


def cargar_stats() -> dict[str, dict[str, float]]:
    if not STATS_JSON.is_file():
        return {}
    try:
        return json.loads(STATS_JSON.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def guardar_stats(stats: dict[str, dict[str, float]]) -> None:
    tmp = STATS_JSON.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(stats, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(STATS_JSON)


def generar_resultados(
    modelos: list[ModeloSpec],
    cols: list[str],
    filas: list[dict[str, str]],
    stats: dict[str, dict[str, float]],
) -> None:
    aliases = [m.alias for m in modelos]
    jueces_por_autor: dict[str, list[str]] = {}
    for col in cols:
        m = re.fullmatch(r"eval_(.+)_a_(.+)_resp", col)
        if m:
            juez, autor = m.group(1), m.group(2)
            jueces_por_autor.setdefault(autor, []).append(juez)

    n_modelos = len(modelos)
    metricas_orden = [
        "% correctas (2)",
        "% no lo sabe (1)",
        "% incorrectas (0)",
        "% sin alucinar (1 o 2)",
        "Comprension media",
        "Puntos comprension",
        "% correctas (sin autoeval)",
        "Comprension media (sin autoeval)",
        "Tokens/s medio",
        "Primer token (TTFT)",
        "Vram media",
        "Vram pico",
        "Velocidad media",
        "Tiempo de ejecucion",
        "Respondidas",
        "Evaluaciones",
    ]
    tabla: dict[str, dict[str, str]] = {m: {"metrica": m} for m in metricas_orden}

    for alias in aliases:
        evals: list[tuple[str, int, int]] = []
        for juez in jueces_por_autor.get(alias, []):
            col_r = f"eval_{juez}_a_{alias}_resp"
            col_c = f"eval_{juez}_a_{alias}_comp"
            for f in filas:
                rv, cv = f.get(col_r, ""), f.get(col_c, "")
                if rv in ("0", "1", "2") and cv.isdigit():
                    evals.append((juez, int(rv), int(cv)))

        total = len(evals)
        if total:
            c2 = sum(1 for _, r, _ in evals if r == 2)
            c1 = sum(1 for _, r, _ in evals if r == 1)
            c0 = sum(1 for _, r, _ in evals if r == 0)
            puntos = sum(c for _, _, c in evals)
            comp_media = puntos / total
            tabla["% correctas (2)"][alias] = f"{c2 / total * 100:.2f}% ({c2}/{total})"
            tabla["% no lo sabe (1)"][alias] = f"{c1 / total * 100:.2f}% ({c1}/{total})"
            tabla["% incorrectas (0)"][alias] = f"{c0 / total * 100:.2f}% ({c0}/{total})"
            tabla["% sin alucinar (1 o 2)"][alias] = f"{(c2 + c1) / total * 100:.2f}%"
            tabla["Comprension media"][alias] = f"{comp_media:.2f} / {n_modelos}"
            tabla["Puntos comprension"][alias] = f"{puntos} / {total * n_modelos}"
        else:
            for m in (
                "% correctas (2)",
                "% no lo sabe (1)",
                "% incorrectas (0)",
                "% sin alucinar (1 o 2)",
                "Comprension media",
                "Puntos comprension",
            ):
                tabla[m][alias] = "N/A"

        sin_auto = [(r, c) for j, r, c in evals if j != alias]
        if sin_auto:
            sa_total = len(sin_auto)
            sa_c2 = sum(1 for r, _ in sin_auto if r == 2)
            sa_comp = sum(c for _, c in sin_auto) / sa_total
            tabla["% correctas (sin autoeval)"][alias] = f"{sa_c2 / sa_total * 100:.2f}% ({sa_c2}/{sa_total})"
            tabla["Comprension media (sin autoeval)"][alias] = f"{sa_comp:.2f} / {n_modelos}"
        else:
            tabla["% correctas (sin autoeval)"][alias] = "N/A"
            tabla["Comprension media (sin autoeval)"][alias] = "N/A"

        st = stats.get(alias, {})
        tabla["Tokens/s medio"][alias] = f"{st['tokens_por_seg']:.2f} tok/s" if "tokens_por_seg" in st else "N/A"
        tabla["Primer token (TTFT)"][alias] = f"{st['ttft_medio']:.2f} s" if "ttft_medio" in st else "N/A"
        tabla["Vram media"][alias] = f"{st['vram_media']:.2f} GB" if "vram_media" in st else "N/A"
        tabla["Vram pico"][alias] = f"{st['vram_pico']:.2f} GB" if "vram_pico" in st else "N/A"
        tabla["Velocidad media"][alias] = f"{st['velocidad_media']:.2f} s/resp" if "velocidad_media" in st else "N/A"
        tabla["Tiempo de ejecucion"][alias] = f"{st['tiempo_ejecucion']:.2f} s" if "tiempo_ejecucion" in st else "N/A"

        respondidas = sum(1 for f in filas if f.get(f"resp_{alias}"))
        tabla["Respondidas"][alias] = f"{respondidas}/{len(filas)}"
        tabla["Evaluaciones"][alias] = str(total)

    tmp = RES_CSV.with_suffix(".csv.tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["metrica", *aliases])
        w.writeheader()
        w.writerows(tabla.values())
    tmp.replace(RES_CSV)


def responder_pregunta(ruta: Path, fila: dict[str, str]) -> tuple[str, dict]:
    coche = f"{fila['marca']} {fila['modelo']} {fila['anio']}".strip()
    mensajes = [
        {
            "role": "system",
            "content": (
                "Responde en español de forma clara y breve usando únicamente el fragmento del manual. "
                "Si el fragmento no contiene información suficiente para responder, indícalo claramente."
            ),
        },
        {
            "role": "user",
            "content": f"Vehículo: {coche}\nPregunta: {fila['pregunta']}\n\nFragmento:\n{fila['texto']}",
        },
    ]
    return llamar_llm_con_metricas(str(ruta), mensajes, temperature=0, num_predict=3072, timeout=180)


def evaluar_ranking(
    ruta: Path,
    juez: str,
    fila: dict[str, str],
    autores: list[str],
) -> dict[str, tuple[int, int]]:
    orden = list(autores)
    random.Random(f"{juez}:{fila['numero_chunk']}").shuffle(orden)
    etiquetas = list(string.ascii_uppercase[: len(orden)])
    etiqueta_a_autor = dict(zip(etiquetas, orden))
    n = len(orden)

    bloque_resps = "\n\n".join(
        f"--- Respuesta {etq} ---\n{fila[f'resp_{autor}']}"
        for etq, autor in etiqueta_a_autor.items()
    )
    mensajes = [
        {
            "role": "system",
            "content": (
                f"Evalúa de forma objetiva las {n} respuestas anónimas dadas a la pregunta usando el chunk del manual. "
                "No sabes qué modelo escribió cada una. Devuelve solo JSON con 'evaluaciones', una entrada por cada id "
                f"({', '.join(etiquetas)}):\n"
                "- respuesta: 2 si es correcta según el chunk, 1 si indica que no puede saberlo porque no aparece en el chunk, 0 si es incorrecta.\n"
                f"- ranking: ordena TODAS las respuestas de peor a mejor asignando un número único del 1 al {n} "
                f"(1 = la peor, {n} = la mejor, sin empates)."
            ),
        },
        {
            "role": "user",
            "content": (
                f"Pregunta: {fila['pregunta']}\n\n"
                f"Chunk:\n{fila['texto']}\n\n"
                f"Respuestas:\n{bloque_resps}"
            ),
        },
    ]
    esquema = esquema_ranking(etiquetas)
    bruto = ""
    for temp, fmt in ((0, esquema), (0.2, esquema), (0.2, None)):
        bruto, _ = llamar_llm_con_metricas(
            str(ruta), mensajes, formato=fmt, temperature=temp, num_predict=4096, timeout=180
        )
        m = re.search(r"\{.*\}", bruto, re.S)
        if not m:
            continue
        try:
            items = json.loads(m.group(0))["evaluaciones"]
            por_id = {it["id"]: (int(it["respuesta"]), int(it["ranking"])) for it in items}
            if set(por_id) == set(etiquetas) and sorted(r for _, r in por_id.values()) == list(range(1, n + 1)):
                return {etiqueta_a_autor[etq]: vals for etq, vals in por_id.items()}
        except (ValueError, KeyError, TypeError):
            pass
    raise ValueError(f"JSON de ranking inválido: {bruto!r}")


def main() -> None:
    global _modelo_benchmark_actual
    os.environ["ENGINEX_BENCHMARK_PROCESS"] = "1"
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(128 + signal.SIGTERM))
    try:
        os.nice(10)
    except OSError:
        pass
    servidor_control = _iniciar_servidor_control()
    modelos = cargar_modelos()
    cols, filas = cargar_o_inicializar_csv()
    stats = cargar_stats()

    for m in modelos:
        col = f"resp_{m.alias}"
        if col not in cols:
            cols.append(col)
    for juez in modelos:
        for autor in modelos:
            for suf in ("resp", "comp"):
                col = f"eval_{juez.alias}_a_{autor.alias}_{suf}"
                if col not in cols:
                    cols.append(col)

    try:
        # Fase 1: cada modelo responde todas las preguntas en español
        for spec in modelos:
            alias = spec.alias
            col = f"resp_{alias}"
            pendientes = [i for i, f in enumerate(filas) if not f.get(col)]
            if not pendientes:
                continue
            _modelo_benchmark_actual = alias
            print(f"\n[Respuestas] Preparando {alias} ({len(pendientes)}/{len(filas)} pendientes)...")
            esperar_vram_disponible(f"Antes de descargar {alias}")
            with modelo_en_disco(spec) as ruta:
                info_gpu = vram_info_gb()
                min_libre = vram_necesaria_modelo_gb(spec.rutas, info_gpu[2]) if info_gpu is not None else 0.0
                esperar_vram_disponible(f"Antes de cargar {alias}", min_libre_gb=min_libre)
                vram_base = vram_nvidia_smi()
                pid_llama = _cargar_llama_benchmark(ruta)
                tiempos_q: list[float] = []
                vrams_q: list[float] = []
                ttfts_q: list[float] = []
                tps_q: list[float] = []
                tiempo_pausa = 0.0
                t_total_ini = time.monotonic()
                try:
                    for n, idx in enumerate(pendientes, 1):
                        while True:
                            pid_llama, pausa = pausar_si_vram_saturada(
                                ruta, pid_llama, min_libre, f"Respuestas {alias}"
                            )
                            tiempo_pausa += pausa
                            t_q = time.monotonic()
                            try:
                                resp_texto, m_llm = responder_pregunta(ruta, filas[idx])
                                break
                            except (OSError, URLError, HTTPClientException, TimeoutError, ValueError) as exc:
                                if not (_pausa_web_activa() or _interrumpido_por_pausa):
                                    raise
                                tiempo_pausa += time.monotonic() - t_q
                                print(
                                    f"[Pausa Web] Respuesta interrumpida ({type(exc).__name__}); "
                                    f"se reintentará chunk {filas[idx]['numero_chunk']}.",
                                    flush=True,
                                )
                        filas[idx][col] = resp_texto
                        tiempos_q.append(time.monotonic() - t_q)
                        if m_llm.get("ttft_s") is not None:
                            ttfts_q.append(m_llm["ttft_s"])
                        if m_llm.get("tokens_por_seg") is not None:
                            tps_q.append(m_llm["tokens_por_seg"])
                        vram = vram_proceso(pid_llama, vram_base)
                        if vram is not None:
                            vrams_q.append(vram)
                        guardar_csv(cols, filas)
                        print(f"  {alias} [{n}/{len(pendientes)}] chunk {filas[idx]['numero_chunk']}")
                finally:
                    _liberar_llama_benchmark(interrumpir=False)
                    _modelo_benchmark_actual = None
                    if tiempos_q:
                        entrada = stats.setdefault(alias, {})
                        n_prev = int(entrada.get("muestras", 0))
                        n_new = len(tiempos_q)
                        tiempo_activo = max(0.0, time.monotonic() - t_total_ini - tiempo_pausa)
                        # Si es una reanudación parcial (no empieza desde 0), acumulamos con lo previo
                        if len(pendientes) == len(filas):
                            n_prev = 0
                            entrada["tiempo_ejecucion"] = tiempo_activo
                        else:
                            entrada["tiempo_ejecucion"] = entrada.get("tiempo_ejecucion", 0.0) + tiempo_activo
                        n_tot = n_prev + n_new
                        entrada["muestras"] = n_tot
                        entrada["velocidad_media"] = (
                            entrada.get("velocidad_media", 0.0) * n_prev + sum(tiempos_q)
                        ) / n_tot
                        if ttfts_q:
                            n_ttft_prev = int(entrada.get("muestras_ttft", n_prev if "ttft_medio" in entrada else 0))
                            n_ttft_tot = n_ttft_prev + len(ttfts_q)
                            entrada["ttft_medio"] = (
                                entrada.get("ttft_medio", 0.0) * n_ttft_prev + sum(ttfts_q)
                            ) / n_ttft_tot
                            entrada["muestras_ttft"] = n_ttft_tot
                        if tps_q:
                            n_tps_prev = int(entrada.get("muestras_tps", n_prev if "tokens_por_seg" in entrada else 0))
                            n_tps_tot = n_tps_prev + len(tps_q)
                            entrada["tokens_por_seg"] = (
                                entrada.get("tokens_por_seg", 0.0) * n_tps_prev + sum(tps_q)
                            ) / n_tps_tot
                            entrada["muestras_tps"] = n_tps_tot
                        if vrams_q:
                            v_media_new = sum(vrams_q) / len(vrams_q)
                            if n_prev > 0 and "vram_media" in entrada:
                                entrada["vram_media"] = (entrada["vram_media"] * n_prev + v_media_new * len(vrams_q)) / (n_prev + len(vrams_q))
                                entrada["vram_pico"] = max(entrada.get("vram_pico", 0.0), max(vrams_q))
                            else:
                                entrada["vram_media"] = v_media_new
                                entrada["vram_pico"] = max(vrams_q)
                        guardar_stats(stats)
                        generar_resultados(modelos, cols, filas, stats)

        # Si hay evaluaciones antiguas en escala 1..10, limpiarlas para rehacer el ranking 1..N
        n_modelos = len(modelos)
        hay_escala_antigua = any(
            col.endswith("_comp") and f.get(col, "").isdigit() and int(f[col]) > n_modelos
            for col in cols if col.startswith("eval_")
            for f in filas
        )
        if hay_escala_antigua:
            print(f"\n[Evaluación] Detectadas notas antiguas (> {n_modelos}); limpiando eval_* para calcular ranking 1..{n_modelos}...")
            for f in filas:
                for col in cols:
                    if col.startswith("eval_"):
                        f[col] = ""
            guardar_csv(cols, filas)

        # Fase 2: evaluación cruzada ciega por ranking (1 = peor .. N = mejor)
        autores = [m.alias for m in modelos]
        for spec in modelos:
            juez = spec.alias
            pendientes = [
                i for i, f in enumerate(filas)
                if any(
                    not f.get(f"eval_{juez}_a_{autor}_resp") or not f.get(f"eval_{juez}_a_{autor}_comp")
                    for autor in autores
                )
            ]
            if not pendientes:
                continue
            _modelo_benchmark_actual = juez
            print(f"\n[Evaluación] Preparando {juez} ({len(pendientes)} preguntas por rankear)...")
            esperar_vram_disponible(f"Antes de descargar juez {juez}")
            with modelo_en_disco(spec) as ruta:
                info_gpu = vram_info_gb()
                min_libre = vram_necesaria_modelo_gb(spec.rutas, info_gpu[2]) if info_gpu is not None else 0.0
                esperar_vram_disponible(f"Antes de cargar juez {juez}", min_libre_gb=min_libre)
                pid_llama = _cargar_llama_benchmark(ruta)
                try:
                    for n, idx in enumerate(pendientes, 1):
                        while True:
                            pid_llama, _ = pausar_si_vram_saturada(
                                ruta, pid_llama, min_libre, f"Evaluación {juez}"
                            )
                            try:
                                res_fila = evaluar_ranking(ruta, juez, filas[idx], autores)
                                break
                            except (OSError, URLError, HTTPClientException, TimeoutError, ValueError) as exc:
                                if not (_pausa_web_activa() or _interrumpido_por_pausa):
                                    raise
                                print(
                                    f"[Pausa Web] Evaluación interrumpida ({type(exc).__name__}); "
                                    f"se reintentará chunk {filas[idx]['numero_chunk']}.",
                                    flush=True,
                                )
                        for autor, (r_val, c_val) in res_fila.items():
                            filas[idx][f"eval_{juez}_a_{autor}_resp"] = str(r_val)
                            filas[idx][f"eval_{juez}_a_{autor}_comp"] = str(c_val)
                        guardar_csv(cols, filas)
                        generar_resultados(modelos, cols, filas, stats)
                        resumen = ", ".join(f"{a}: r={r}/rank={c}" for a, (r, c) in res_fila.items())
                        print(f"  {juez} [{n}/{len(pendientes)}] chunk {filas[idx]['numero_chunk']} -> {resumen}")
                finally:
                    _liberar_llama_benchmark(interrumpir=False)
                    _modelo_benchmark_actual = None
                    generar_resultados(modelos, cols, filas, stats)
    finally:
        _liberar_llama_benchmark(interrumpir=False)
        _cerrar_chatbot_si_gestionado()
        if servidor_control is not None:
            servidor_control.shutdown()
            servidor_control.server_close()

    generar_resultados(modelos, cols, filas, stats)
    print(f"\nBenchmark completado y guardado en {CSV_LOCAL} y {RES_CSV}")


if __name__ == "__main__":
    main()
