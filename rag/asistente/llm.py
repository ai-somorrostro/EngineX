"""Funciones de alto nivel que invocan al LLM para interpretar, traducir y responder."""

import json
import re

from rag.asistente.servidor_llama import (
    descargar_modelo,
    llama_activo,
    llama_pid,
    llamar_llm,
    llamar_llm_con_metricas,
    llamar_ollama,
    parar_llama,
    pausar_benchmark,
    precargar_modelo,
    reanudar_benchmark,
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
    *,
    pendiente: str = "",
    historial: list[dict] | None = None,
) -> dict:
    """Usa el LLM para entender el coche, detectar intención y generar respuesta conversacional."""
    esquema = {
        "type": "object",
        "properties": {
            "marca": {"type": "string"},
            "modelo": {"type": "string"},
            "anio": {"type": ["integer", "null"]},
            "sin_anio": {"type": "boolean"},
            "es_pregunta": {"type": "boolean"},
            "es_catalogo": {"type": "boolean"},
            "marca_catalogo": {"type": "string"},
            "respuesta": {"type": "string"},
        },
        "required": [
            "marca",
            "modelo",
            "anio",
            "sin_anio",
            "es_pregunta",
            "es_catalogo",
            "marca_catalogo",
            "respuesta",
        ],
    }
    catalogo_txt = "\n".join(f"- {m}: {', '.join(mods)}" for m, mods in sorted(catalogo_por_marca.items()))
    actual_txt = json.dumps(
        {
            "marca": marca_actual,
            "modelo": modelo_actual,
            "anio": anio_actual,
            "pregunta_pendiente": pendiente,
        },
        ensure_ascii=False,
    )
    historial_txt = "\n".join(
        f"- {'Usuario' if m.get('rol') == 'usuario' else 'Asistente'}: {m.get('texto', '')}"
        for m in (historial or [])[-6:]
        if m.get("texto")
    )
    contenido = llamar_llm(
        modelo_llm,
        [
            {
                "role": "system",
                "content": (
                    "Eres Antonio Lobato, el asistente de EngineX especializado en coches y manuales de propietario. "
                    "Devuelve solo JSON válido según el esquema.\n"
                    f"Catálogo exacto de marcas y modelos disponibles:\n{catalogo_txt}\n\n"
                    "Reglas de extracción:\n"
                    "1. Si el mensaje menciona un vehículo del catálogo (ej. 'tengo un miata mx-5', '2014-cx-5', 'mi audi a3'), "
                    "elige la marca y el modelo EXACTOS del catálogo (prefiere el modelo base salvo que pida una variante como phev/hybrid/sedan). "
                    "Si el mensaje NO menciona marca ni modelo, conserva marca_actual y modelo_actual. "
                    "Si menciona un coche que NO está en el catálogo, conserva marca_actual y modelo_actual (o déjalos vacíos).\n"
                    "2. Si indica un año (1900-2100), ponlo en anio. Si cambia de modelo y no indica año, pon anio=null. "
                    "Si no cambia de modelo ni indica año, conserva anio_actual.\n"
                    "3. sin_anio=true solo si dice 'sin año' o que no sabe el año.\n"
                    "4. es_catalogo=true si pide listar, ver o comparar modelos, marcas o coches disponibles, o los más potentes/caballos. "
                    "Pon en marca_catalogo la marca sobre la que pregunta (o '' si pregunta en general).\n"
                    "5. es_pregunta=true SOLO si hace una pregunta técnica o pide información/procedimientos del manual de un coche "
                    "(o una pregunta de seguimiento sobre ello). Pon es_pregunta=false si saluda, charla, habla de otro tema, pide el catálogo o solo indica su coche.\n\n"
                    "Reglas para el campo 'respuesta' (siempre en español natural, cercano, con personalidad de Antonio Lobato, 2-4 frases, sin Markdown):\n"
                    "- Sé conversacional, amable y apasionado del motor. No suenes como un formulario ni interrogues al usuario.\n"
                    "- Si el usuario saluda ('hola', 'buenas', etc.): salúdale con energía y cercanía, preséntate brevemente si es el inicio, y pregúntale de forma natural por su coche o de qué tema de coches le apetece hablar.\n"
                    "- Si habla de cualquier tema que NO sea de coches (tiempo, chistes, deportes, comida, etc.): síguele un poco la conversación con humor o simpatía, y luego llévalo con naturalidad hacia los coches (su coche, conducción, F1 o dudas del manual).\n"
                    "- Si es_catalogo=true: presenta los modelos de forma natural (o indica con amabilidad si esa marca no está en el catálogo y menciona las disponibles) y pregúntale cuál es el suyo o cuál le llama la atención.\n"
                    "- Si hizo una pregunta técnica (es_pregunta=true o hay pregunta_pendiente) pero falta marca, modelo o año (y no dijo 'sin año'): explícale con naturalidad que para mirarlo exacto en el manual necesitas saber ese dato que falta (y si solo falta el año, coméntale que puede decir 'sin año').\n"
                    "- Si ya tienes marca, modelo y año completos y no hay consulta técnica nueva: comenta brevemente su coche o sigue la charla y pregúntale qué quiere saber o revisar del manual."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Estado actual: {actual_txt}\n"
                    + (f"Historial reciente:\n{historial_txt}\n" if historial_txt else "")
                    + f"Mensaje del usuario: {mensaje}"
                ),
            },
        ],
        formato=esquema,
        temperature=0.45,
        num_predict=400,
    )
    datos = json.loads(contenido)
    return {
        "marca": str(datos.get("marca") or "").strip(),
        "modelo": str(datos.get("modelo") or "").strip(),
        "anio": datos.get("anio"),
        "sin_anio": bool(datos.get("sin_anio")),
        "es_pregunta": bool(datos.get("es_pregunta")),
        "es_catalogo": bool(datos.get("es_catalogo")),
        "marca_catalogo": str(datos.get("marca_catalogo") or "").strip(),
        "respuesta": str(datos.get("respuesta") or "").strip(),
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
                "Put your answer in respuesta. After each factual claim or step, write [F<number>] "
                 "using the exact excerpt number shown above (example [F1]). "
                 "List those same excerpt numbers in fuentes without the F."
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
    "pausar_benchmark",
    "precargar_modelo",
    "reanudar_benchmark",
    "responder_con_fuentes",
]
