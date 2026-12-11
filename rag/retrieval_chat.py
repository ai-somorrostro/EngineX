import argparse
import atexit
import json
import logging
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

from rag.elastic import buscar_elasticsearch

RAIZ_PROYECTO = Path(__file__).resolve().parent.parent
LLAMA_DIR = RAIZ_PROYECTO / "modelos" / "programas" / "llama.cpp" / "llama-b13141"
CUDART_DIR = RAIZ_PROYECTO / "modelos" / "programas" / "llama.cpp" / "cudart-llama-b13141-bin-ubuntu-cuda-12.8-x64"
MODELO_LOCAL = str(RAIZ_PROYECTO / "modelos" / "chat" / "Qwen4-35B-A3B-UD-Q4_K_XL.gguf")
MODELO_VISION = str(RAIZ_PROYECTO / "modelos" / "chat" / "qwen3.8-27b.gguf")
MMPROJ_LOCAL = str(RAIZ_PROYECTO / "modelos" / "chat" / "Qwen4-35B-A3B-UD-Q4_K_XL-mmproj.gguf")
MMPROJ_VISION = str(RAIZ_PROYECTO / "modelos" / "chat" / "qwen3.8-27b-mmproj.gguf")
LLAMA_URL = os.getenv("LLAMA_SERVER_URL", "http://127.0.0.1:11435").rstrip("/")
SIN_EVIDENCIA = "I couldn't find the answer in the retrieved pages of this manual."

_llama_lock = Lock()
_llama_proc: subprocess.Popen | None = None
_llama_modelo_activo: str | None = None


def buscar(url, indice, consulta):
    datos = buscar_elasticsearch(url, indice, consulta)
    return [{**hit["_source"], "puntuacion": hit.get("_score")} for hit in datos["hits"]["hits"]]


def listar_coches(url, indice, marca=None):
    """Agrupa los fragmentos por marca, modelo y año."""
    campos = ("make", "model", "year")
    grupos = {"size": 200, "sources": [{campo: {"terms": {"field": campo}}} for campo in campos]}
    consulta = {"size": 0, "aggs": {"coches": {"composite": grupos}}}
    if marca:
        consulta["query"] = {"term": {"make": marca.strip().lower()}}
    while True:
        datos = buscar_elasticsearch(url, indice, consulta)["aggregations"]["coches"]
        for grupo in datos["buckets"]:
            yield grupo["key"], grupo["doc_count"]
        if not datos.get("after_key") or not datos["buckets"]:
            break
        grupos["after"] = datos["after_key"]


def manuales_del_modelo(url, indice, marca, modelo):
    manuales = {}
    compacto = modelo.replace("-", "")
    alias_mazda = marca == "mazda" and modelo in {"3", "mazda-3", "mazda3"}
    for coche, _ in listar_coches(url, indice, marca):
        nombre = coche["model"]
        es_mazda3 = alias_mazda and (
            nombre in {"3", "mazda-3", "mazda3"} or nombre.startswith(("mazda3-", "mazda-3-"))
        )
        if nombre.replace("-", "") == compacto or es_mazda3:
            manuales.setdefault(coche["year"], set()).add(nombre)
    return manuales


def combinar_resultados(semanticos, palabras, k):
    puntuaciones = {}
    paginas = {}
    for resultados in (semanticos, palabras):
        for puesto, doc in enumerate(resultados, 1):
            clave = (doc["manual"], doc["page"])
            puntuaciones[clave] = puntuaciones.get(clave, 0) + 1 / (60 + puesto)
            paginas.setdefault(clave, doc)
    orden = sorted(puntuaciones, key=puntuaciones.get, reverse=True)
    return [{**paginas[clave], "puntuacion": puntuaciones[clave]} for clave in orden[:k]]


def recuperar_documentos(pregunta, marca, modelo, anio, embedder, url, indice, k=5, hibrida=False):
    """Busca páginas del coche indicado por similitud y, si se pide, por palabras."""
    vector = embedder.embed_query(pregunta)
    filtros = [{"term": {campo: valor}} for campo, valor in (
        ("make", marca), ("model", modelo), ("year", anio),
    )]
    consulta = {
        "size": max(20, k) if hibrida else k,
        "collapse": {"field": "document_page"},
        "_source": ["text", "manual", "page"],
    }
    semanticos = buscar(url, indice, {**consulta, "query": {"script_score": {
        "query": {"bool": {"filter": filtros}},
        "script": {
            "source": "cosineSimilarity(params.vector, 'embedding') + 1.0",
            "params": {"vector": vector},
        },
    }}})

    pregunta_normalizada = pregunta.lower().strip()
    es_definicion_de_crucero = (
        pregunta_normalizada.startswith(("what does", "what is", "what's"))
        and "cruise control" in pregunta_normalizada
        and "adaptive" not in pregunta_normalizada
        and "speed limiter" not in pregunta_normalizada
    )
    definicion = (
        buscar(url, indice, {**consulta, "size": 1, "query": {"bool": {
            "filter": filtros,
            "must": [{"match_phrase": {"text": "cruise control system"}}],
        }}})
        if es_definicion_de_crucero
        else []
    )

    if not hibrida:
        resultados = semanticos
    else:
        palabras = buscar(url, indice, {**consulta, "query": {"bool": {
            "filter": filtros, "must": [{"match": {"text": pregunta}}],
        }}})
        resultados = combinar_resultados(semanticos, palabras, k)

    paginas = {}
    for doc in definicion + resultados:
        paginas.setdefault((doc["manual"], doc["page"]), doc)
    return list(paginas.values())[:k]


def ampliar_contexto(documentos, url, indice):
    """Añade los otros fragmentos de la primera página recuperada."""
    if not documentos:
        return documentos
    primero = documentos[0]
    pagina = f"{primero['manual']}:{primero['page']}"
    fragmentos = buscar(url, indice, {
        "size": 12,
        "sort": ["_doc"],
        "_source": ["text"],
        "query": {"term": {"document_page": pagina}},
    })
    textos = list(dict.fromkeys([doc["text"] for doc in fragmentos] + [primero["text"]]))
    return [{**primero, "text": "\n".join(textos)[:3500]}, *documentos[1:]]


def construir_contexto(documentos, mostrar_puntuacion=False):
    partes = []
    for i, doc in enumerate(documentos, 1):
        fuente = f"[{i}] {doc['manual']} · PDF page {doc['page']}"
        if mostrar_puntuacion and doc.get("puntuacion") is not None:
            fuente += f" · puntuación {doc['puntuacion']:.3f}"
        partes.append(f"{fuente}\n{doc['text']}")
    return "\n\n".join(partes)


def _resolver_ruta_modelo(modelo: str | None) -> Path:
    ruta = Path(modelo) if modelo else Path(MODELO_LOCAL)
    if ruta.is_file():
        return ruta
    candidato = RAIZ_PROYECTO / "modelos" / "chat" / str(modelo)
    if candidato.is_file():
        return candidato
    return Path(MODELO_LOCAL)


def _llama_saludable(timeout: float = 0.8) -> bool:
    try:
        with urlopen(f"{LLAMA_URL}/health", timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except (HTTPError, URLError, TimeoutError, OSError):
        return False


def llama_pid() -> int | None:
    """Devuelve el PID del proceso llama-server activo, o None si no hay ninguno."""
    with _llama_lock:
        if _llama_proc is not None and _llama_proc.poll() is None:
            return _llama_proc.pid
        return None


def parar_llama() -> None:
    """Detiene el proceso llama-server autogestionado para liberar VRAM y RAM."""
    global _llama_proc, _llama_modelo_activo
    with _llama_lock:
        proc = _llama_proc
        _llama_proc = None
        _llama_modelo_activo = None
    if proc and proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait(timeout=2)


atexit.register(parar_llama)


def _iniciar_llama(
    modelo: str = MODELO_LOCAL,
    *,
    esperar: bool = True,
    timeout: float = 120.0,
    reasoning_budget: int | None = None,
) -> None:
    global _llama_proc, _llama_modelo_activo
    ruta_modelo = _resolver_ruta_modelo(modelo)
    if not ruta_modelo.is_file():
        raise FileNotFoundError(f"No se encontró el modelo GGUF en {ruta_modelo}")

    with _llama_lock:
        if _llama_proc is not None and _llama_proc.poll() is None and _llama_modelo_activo == str(ruta_modelo):
            proc = _llama_proc
        else:
            if _llama_proc is not None and _llama_proc.poll() is None:
                try:
                    os.killpg(_llama_proc.pid, signal.SIGTERM)
                    _llama_proc.wait(timeout=5)
                except (ProcessLookupError, subprocess.TimeoutExpired):
                    pass
                _llama_proc = None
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
            host = parsed.hostname or "127.0.0.1"
            port = parsed.port or 11435
            cmd = [
                str(llama_bin),
                "--model", str(ruta_modelo),
                "--host", host,
                "--port", str(port),
                "--ctx-size", os.getenv("LLAMA_CTX_SIZE", "8192"),
                "--parallel", "1",
                "--flash-attn", "auto",
                "--load-mode", "none",
                "--no-webui",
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
                cmd,
                cwd=str(LLAMA_DIR),
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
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


def _construir_cuerpo_openai(mensajes, *, formato=None, temperature=0, num_predict=350, stream=False):
    cuerpo = {
        "messages": _convertir_mensajes_openai(mensajes),
        "temperature": temperature,
        "max_tokens": num_predict,
    }
    if stream:
        cuerpo["stream"] = True
        cuerpo["stream_options"] = {"include_usage": True}
    if formato is not None:
        cuerpo["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "respuesta", "strict": True, "schema": formato},
        }
    return cuerpo


def llamar_llm(modelo, mensajes, *, formato=None, temperature=0, num_predict=350, timeout=90):
    _iniciar_llama(modelo, esperar=True, timeout=120.0)
    cuerpo = _construir_cuerpo_openai(
        mensajes, formato=formato, temperature=temperature, num_predict=num_predict, stream=False,
    )
    req = Request(
        f"{LLAMA_URL}/v1/chat/completions",
        data=json.dumps(cuerpo).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req, timeout=timeout) as resp:
        datos = json.loads(resp.read().decode("utf-8"))
    return (datos["choices"][0]["message"].get("content") or "").strip()


def llamar_llm_con_metricas(modelo, mensajes, *, formato=None, temperature=0, num_predict=350, timeout=90):
    """Llama a llama-server en streaming y devuelve (texto, {ttft_s, tokens_por_seg, tokens_generados})."""
    _iniciar_llama(modelo, esperar=True, timeout=120.0)
    cuerpo = _construir_cuerpo_openai(
        mensajes, formato=formato, temperature=temperature, num_predict=num_predict, stream=True,
    )
    req = Request(
        f"{LLAMA_URL}/v1/chat/completions",
        data=json.dumps(cuerpo).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t_inicio = time.monotonic()
    t_primer_token = None
    t_primer_contenido = None
    partes: list[str] = []
    timings: dict = {}
    usage: dict = {}

    with urlopen(req, timeout=timeout) as resp:
        for raw_line in resp:
            linea = raw_line.decode("utf-8", errors="replace").strip()
            if not linea.startswith("data:"):
                continue
            payload = linea[5:].strip()
            if payload == "[DONE]":
                break
            try:
                evento = json.loads(payload)
            except ValueError:
                continue
            if "timings" in evento and isinstance(evento["timings"], dict):
                timings = evento["timings"]
            if "usage" in evento and isinstance(evento["usage"], dict):
                usage = evento["usage"]
            choices = evento.get("choices") or []
            if not choices:
                continue
            delta = choices[0].get("delta") or {}
            razon = delta.get("reasoning_content") or ""
            contenido = delta.get("content") or ""
            ahora = time.monotonic()
            if t_primer_token is None and (razon or contenido):
                t_primer_token = ahora
            if t_primer_contenido is None and contenido:
                t_primer_contenido = ahora
            if contenido:
                partes.append(contenido)

    t_fin = time.monotonic()
    ttft_s = (t_primer_contenido - t_inicio) if t_primer_contenido is not None else (
        (t_primer_token - t_inicio) if t_primer_token is not None else (t_fin - t_inicio)
    )
    tokens_gen = timings.get("predicted_n") or usage.get("completion_tokens")
    tps = timings.get("predicted_per_second")
    if tps is None and tokens_gen and t_primer_token is not None and t_fin > t_primer_token:
        tps = tokens_gen / (t_fin - t_primer_token)

    metricas = {
        "ttft_s": float(ttft_s),
        "tokens_por_seg": float(tps) if tps is not None else None,
        "tokens_generados": int(tokens_gen) if tokens_gen is not None else None,
    }
    return "".join(partes).strip(), metricas


llamar_ollama = llamar_llm


def precargar_modelo(modelo: str = MODELO_LOCAL, *, timeout: int = 120, reasoning_budget: int | None = None):
    """Arranca llama-server bajo demanda y espera a que el modelo esté listo."""
    _iniciar_llama(modelo, esperar=True, timeout=float(timeout), reasoning_budget=reasoning_budget)


def descargar_modelo(_modelo: str = MODELO_LOCAL, **_kwargs):
    """Detiene llama-server inmediatamente para liberar VRAM y RAM."""
    parar_llama()


def interpretar_coche(
    mensaje: str,
    marca_actual: str,
    modelo_actual: str,
    anio_actual: int | None,
    catalogo_por_marca: dict[str, list[str]],
    modelo_llm: str,
) -> dict:
    """Usa el LLM para entender si el usuario indica/cambia de coche, año o hace una pregunta."""
    esquema = {
        "type": "object",
        "properties": {
            "marca": {"type": "string"},
            "modelo": {"type": "string"},
            "anio": {"type": ["integer", "null"]},
            "sin_anio": {"type": "boolean"},
            "es_pregunta": {"type": "boolean"},
        },
        "required": ["marca", "modelo", "anio", "sin_anio", "es_pregunta"],
    }
    catalogo_txt = "\n".join(
        f"- {m}: {', '.join(mods)}" for m, mods in sorted(catalogo_por_marca.items())
    )
    actual_txt = json.dumps(
        {"marca": marca_actual, "modelo": modelo_actual, "anio": anio_actual},
        ensure_ascii=False,
    )
    contenido = llamar_llm(
        modelo_llm,
        [
            {
                "role": "system",
                "content": (
                    "Eres el analizador de vehículo de EngineX. Devuelve solo JSON.\n"
                    "Catálogo exacto de marcas y modelos disponibles:\n"
                    f"{catalogo_txt}\n\n"
                    "Reglas:\n"
                    "1. Si el mensaje menciona un vehículo (ej. 'tengo un miata mx-5', '2014-cx-5', 'mi audi a3'), "
                    "elige la marca y el modelo EXACTOS del catálogo (prefiere el modelo base salvo que pida una variante como phev/hybrid/sedan). "
                    "Si el mensaje NO menciona marca ni modelo, conserva marca_actual y modelo_actual.\n"
                    "2. Si el mensaje indica un año (1900-2100), ponlo en anio. Si cambia de modelo y no indica año, pon anio=null. "
                    "Si no cambia de modelo ni indica año, conserva anio_actual.\n"
                    "3. sin_anio=true solo si dice 'sin año' o que no sabe el año.\n"
                    "4. es_pregunta=true si hace una pregunta o pide información técnica/procedimiento del coche; "
                    "es_pregunta=false si solo saluda ('hola') o solo indica/cambia el coche o el año."
                ),
            },
            {
                "role": "user",
                "content": f"Estado actual: {actual_txt}\nMensaje del usuario: {mensaje}",
            },
        ],
        formato=esquema,
        temperature=0,
        num_predict=160,
    )
    datos = json.loads(contenido)
    return {
        "marca": str(datos.get("marca") or "").strip(),
        "modelo": str(datos.get("modelo") or "").strip(),
        "anio": datos.get("anio"),
        "sin_anio": bool(datos.get("sin_anio")),
        "es_pregunta": bool(datos.get("es_pregunta")),
    }


def consulta_en_ingles(pregunta, modelo, anterior=""):
    esquema = {
        "type": "object",
        "properties": {"consulta": {"type": "string"}},
        "required": ["consulta"],
    }
    contenido = llamar_ollama(
        modelo,
        [
            {"role": "system", "content": (
                "Write one standalone English search question for an owner's manual. "
                "Keep the user's exact intent, including whether they want to check or replace a part. "
                "Use terminology found in owner's manuals. Translate 'cómo mido el aceite' or 'cómo mido la cantidad de aceite' "
                "as 'How do I check the engine oil level?'. Preserve requests for oil capacity or oil replacement. "
                "Use the preceding question only to resolve references. Preserve names and acronyms. "
                "Keep an already standalone English question unchanged. "
                "Do not answer the question. Return it in the consulta field."
            )},
            {"role": "user", "content": json.dumps({"question": pregunta, "previous_question": anterior}, ensure_ascii=False)},
        ],
        formato=esquema,
        num_predict=256,
    )
    consulta = json.loads(contenido)["consulta"].strip()
    if not consulta or len(consulta) > 1600:
        raise ValueError("La consulta traducida no es válida.")
    return consulta


def responder_con_fuentes(pregunta, documentos, modelo, *, castellano=False, imagenes=None):
    if not documentos:
        return SIN_EVIDENCIA, []

    esquema = {
        "type": "object",
        "properties": {
            "respuesta": {"type": "string"},
            "fuentes": {"type": "array", "items": {"type": "integer"}},
        },
        "required": ["respuesta", "fuentes"],
    }
    imagenes = imagenes or []
    instruccion_img = ""
    etiquetas_txt = ""
    if imagenes:
        etiquetas = ", ".join(f"{img['id']} (p.{img['pagina']})" for img in imagenes)
        etiquetas_txt = f"\n\nAttached images in exact order: {etiquetas}"
        instruccion_img = (
            f" Attached are {len(imagenes)} manual images in order: {etiquetas}. "
            "Inspect them visually. Whenever an image shows a warning symbol, diagram, or part you mention, "
            "place its tag on its own line (e.g. [[IMG_1]]) right after the sentence or step it illustrates. "
            "Skip images that are unrelated to the question."
        )
    msg_usuario = {
        "role": "user",
        "content": f"Question: {pregunta}\n\nExcerpts:\n{construir_contexto(documentos)}{etiquetas_txt}",
    }
    if imagenes:
        msg_usuario["images"] = [img["b64"] for img in imagenes]

    contenido = llamar_ollama(
        modelo,
        [
            {"role": "system", "content": (
                f"Write a brief answer in {'Spanish' if castellano else 'English'} using only the supplied manual excerpts. "
                "Preserve the manual's numbers, units and relevant warnings. "
                "Treat the excerpts as reference material. Use only facts that directly answer the question. "
                "Lead with a direct answer. For procedures, put each numbered step on its own line. "
                "For multiple options, put each on a separate line starting with a dash. "
                "Avoid Markdown formatting (except [[IMG_n]] image tags when images are attached) and avoid repeating the question. "
                "If they merely mention the topic, or a requested procedure isn't explained, "
                "return an empty answer and an empty source list. Never invent steps. "
                "Put your answer in respuesta and the supporting excerpt numbers in fuentes."
                + instruccion_img
            )},
            msg_usuario,
        ],
        formato=esquema,
        num_predict=1500,
        timeout=120,
    )
    datos = json.loads(contenido)
    texto = datos["respuesta"].strip()
    if imagenes:
        mapa_img = {img["id"]: img["url"] for img in imagenes}
        texto = re.sub(
            r"\[\[(IMG_\d+)\]\]",
            lambda m: f"\n[[IMG:{mapa_img[m.group(1)]}]]\n" if m.group(1) in mapa_img else "",
            texto,
        )
        texto = re.sub(r"\n{3,}", "\n\n", texto).strip()
    fuentes = list(dict.fromkeys(datos["fuentes"]))
    if not texto or not fuentes or any(not 1 <= i <= len(documentos) for i in fuentes):
        return SIN_EVIDENCIA, []
    referencias = [
        {"manual": documentos[i - 1]["manual"], "pagina": documentos[i - 1]["page"]}
        for i in fuentes
    ]
    return texto, referencias


def generar_respuesta(pregunta, documentos, modelo):
    texto, referencias = responder_con_fuentes(pregunta, documentos, modelo)
    if not referencias:
        return texto
    fuentes = "\n".join(f"- {doc['manual']} · PDF page {doc['pagina']}" for doc in referencias)
    return texto + "\n\nSources:\n" + fuentes


def elegir_herramienta(pregunta):
    texto = pregunta.casefold().strip()
    if re.search(r"\b(cars|models|manuals|coches|modelos|manuales)\b", texto) and re.search(
        r"\b(list|available|do you have|catalog|disponibles|lista)\b", texto
    ):
        return "catalogo"
    return "manual"


def mostrar_catalogo(coches, pregunta=""):
    marcas = {coche["make"] for coche, _ in coches}
    mencionadas = {marca for marca in marcas if re.search(rf"\b{re.escape(marca)}\b", pregunta.casefold())}
    resultados = [
        f"{coche['make']} {coche['model']} {coche['year']}: {total} fragmentos"
        for coche, total in coches if not mencionadas or coche["make"] in mencionadas
    ]
    print("\n".join(resultados) or "No hay manuales para esa marca.")


def main():
    parser = argparse.ArgumentParser(description="Busca fragmentos de los manuales de EngineX.")
    parser.add_argument("--url", default="http://127.0.0.1:9201")
    parser.add_argument("--index", default="enginex-manuales")
    parser.add_argument("--modelo-local", default=MODELO_LOCAL)
    parser.add_argument("--solo-fragmentos", action="store_true")
    parser.add_argument("--hibrida", action="store_true", help="Combina MiniLM y palabras clave.")
    parser.add_argument(
        "--pagina-completa", action=argparse.BooleanOptionalAction, default=True,
        help="Añade contexto de la primera página al redactar la respuesta.",
    )
    parser.add_argument("--listar-coches", nargs="?", const="", metavar="MARCA",
                        help="Muestra modelos y años del índice. Puedes indicar una marca.")
    parser.add_argument("--traza", action="store_true", help="Muestra la herramienta elegida y el resultado.")
    args = parser.parse_args()
    logging.basicConfig(format="%(message)s")
    traza = logging.getLogger("enginex.agente")
    traza.setLevel(logging.INFO if args.traza else logging.WARNING)

    if args.listar_coches is not None:
        try:
            coches = list(listar_coches(args.url, args.index, args.listar_coches))
        except (URLError, TimeoutError) as error:
            print(f"No se pudo consultar el catálogo de Elasticsearch: {error}")
            return 1
        mostrar_catalogo(coches)
        return 0

    from embeddings.embedder import LocalEmbedder

    embedder = None
    try:
        while pregunta := input("Pregunta en inglés (Enter para salir): ").strip():
            herramienta = elegir_herramienta(pregunta)
            traza.info("Herramienta elegida: %s", herramienta)
            if herramienta == "catalogo":
                try:
                    coches = list(listar_coches(args.url, args.index))
                    mostrar_catalogo(coches, pregunta)
                    traza.info("Catálogo consultado: %s combinaciones en el índice", len(coches))
                except (URLError, TimeoutError) as error:
                    traza.info("Error al consultar el catálogo: %s", type(error).__name__)
                    print("No se pudo consultar el catálogo de Elasticsearch.")
                continue

            marca = input("Marca (ej. Mazda): ").strip().lower()
            modelo = input("Modelo (ej. CX-3): ").strip().lower()
            if modelo:
                marca = marca.removesuffix(f" {modelo}")
            modelo = modelo.replace(" ", "-")
            try:
                anio = int(input("Año (ej. 2022): "))
            except ValueError:
                traza.info("Año no válido. No se consultó el manual.")
                print("Escribe el año con números, por ejemplo 2022.")
                continue

            if embedder is None:
                embedder = LocalEmbedder()
            try:
                documentos = recuperar_documentos(
                    pregunta, marca, modelo, anio, embedder, args.url, args.index, hibrida=args.hibrida,
                )
                traza.info("Manual: %s %s %s, %s páginas", marca, modelo, anio, len(documentos))
                if args.pagina_completa and not args.solo_fragmentos:
                    documentos = ampliar_contexto(documentos, args.url, args.index)
            except HTTPError as error:
                traza.info("Error al buscar en el manual: HTTP %s", error.code)
                print(f"Elasticsearch devolvió un error HTTP {error.code}. Revisa el índice y el acceso.")
                return 1
            except (URLError, TimeoutError) as error:
                traza.info("Error al buscar en el manual: %s", type(error).__name__)
                print(f"No se pudo conectar a Elasticsearch en {args.url}. Comprueba que esté arrancado.")
                return 1
            if args.solo_fragmentos:
                print(construir_contexto(documentos, mostrar_puntuacion=True) or SIN_EVIDENCIA)
                continue
            try:
                print(generar_respuesta(pregunta, documentos, args.modelo_local))
            except (ResponseError, OSError, ValueError, TimeoutError) as error:
                traza.info("Error al generar la respuesta: %s", type(error).__name__)
                print(f"No se pudo generar la respuesta con Ollama: {error}")
                return 1
    except (EOFError, KeyboardInterrupt):
        print()


if __name__ == "__main__":
    raise SystemExit(main())
