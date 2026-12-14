"""Funciones de alto nivel que invocan al LLM para interpretar, traducir y responder."""

import json
import re

from rag.asistente.servidor_llama import (
    descargar_modelo,
    llama_pid,
    llamar_llm,
    llamar_llm_con_metricas,
    llamar_ollama,
    parar_llama,
    precargar_modelo,
)
from rag.infra.config import SIN_EVIDENCIA


def construir_contexto(documentos, mostrar_puntuacion=False):
    """Formatea los fragmentos recuperados con su manual, página y puntuación opcional."""
    partes = []
    for i, doc in enumerate(documentos, 1):
        fuente = f"[{i}] {doc['manual']} · PDF page {doc['page']}"
        if mostrar_puntuacion and doc.get("puntuacion") is not None:
            fuente += f" · puntuación {doc['puntuacion']:.3f}"
        partes.append(f"{fuente}\n{doc['text']}")
    return "\n\n".join(partes)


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
    catalogo_txt = "\n".join(f"- {m}: {', '.join(mods)}" for m, mods in sorted(catalogo_por_marca.items()))
    actual_txt = json.dumps({"marca": marca_actual, "modelo": modelo_actual, "anio": anio_actual}, ensure_ascii=False)
    contenido = llamar_llm(
        modelo_llm,
        [
            {
                "role": "system",
                "content": (
                    "Eres el analizador de vehículo de EngineX. Devuelve solo JSON.\n"
                    f"Catálogo exacto de marcas y modelos disponibles:\n{catalogo_txt}\n\n"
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
            {"role": "user", "content": f"Estado actual: {actual_txt}\nMensaje del usuario: {mensaje}"},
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
    """Reescribe la pregunta del usuario en inglés técnico de manuales de propietario."""
    esquema = {
        "type": "object",
        "properties": {"consulta": {"type": "string"}},
        "required": ["consulta"],
    }
    contenido = llamar_llm(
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
    """Genera una respuesta fundamentada en los fragmentos recuperados y devuelve sus citas."""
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
    instruccion_img = etiquetas_txt = ""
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

    contenido = llamar_llm(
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
    return texto, [{"manual": documentos[i - 1]["manual"], "pagina": documentos[i - 1]["page"]} for i in fuentes]


def generar_respuesta(pregunta, documentos, modelo):
    """Formatea la respuesta con la lista de fuentes citadas."""
    texto, referencias = responder_con_fuentes(pregunta, documentos, modelo)
    if not referencias:
        return texto
    fuentes = "\n".join(f"- {doc['manual']} · PDF page {doc['pagina']}" for doc in referencias)
    return texto + "\n\nSources:\n" + fuentes


__all__ = [
    "construir_contexto",
    "consulta_en_ingles",
    "descargar_modelo",
    "generar_respuesta",
    "interpretar_coche",
    "llama_pid",
    "llamar_llm",
    "llamar_llm_con_metricas",
    "llamar_ollama",
    "parar_llama",
    "precargar_modelo",
    "responder_con_fuentes",
]
