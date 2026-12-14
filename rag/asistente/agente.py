"""Bucle agéntico de búsqueda sobre Elasticsearch con límite de pasos y traza."""

import json
import time
from urllib.error import HTTPError, URLError

from rag.asistente.busqueda import buscar_palabras_clave, buscar_por_fecha_fuente, recuperar_documentos
from rag.asistente.catalogo import agregacion_catalogo
from rag.asistente.llm import llamar_llm
from rag.infra.config import MODELO_LOCAL

_ESQUEMA_AGENTE = {
    "type": "object",
    "properties": {
        "herramienta": {
            "type": "string",
            "enum": [
                "busqueda_semantica",
                "busqueda_palabras_clave",
                "filtro_fecha_fuente",
                "agregacion_catalogo",
                "finalizar",
            ],
        },
        "motivo": {"type": "string"},
        "consulta": {"type": "string"},
        "marca": {"type": ["string", "null"]},
        "modelo": {"type": ["string", "null"]},
        "anio": {"type": ["integer", "null"]},
        "anio_desde": {"type": ["integer", "null"]},
        "anio_hasta": {"type": ["integer", "null"]},
        "manual": {"type": ["string", "null"]},
        "agrupar_por": {"type": ["string", "null"], "enum": ["make", "model", "year", None]},
    },
    "required": ["herramienta", "motivo", "consulta"],
}

_SISTEMA_AGENTE = (
    "Eres el agente de búsqueda de EngineX sobre Elasticsearch. "
    "Decide qué herramienta usar para reunir la mejor evidencia antes de responder.\n"
    "Herramientas disponibles:\n"
    "- busqueda_semantica: búsqueda vectorial por significado en inglés (consulta, marca, modelo, anio).\n"
    "- busqueda_palabras_clave: búsqueda léxica exacta/palabras clave en inglés (consulta, marca, modelo, anio, manual).\n"
    "- filtro_fecha_fuente: filtra por rango de años (anio_desde, anio_hasta), marca, modelo o nombre de manual.\n"
    "- agregacion_catalogo: cuenta manuales, páginas y fragmentos agrupados por 'make', 'model' o 'year'.\n"
    "- finalizar: cuando ya tienes suficiente evidencia o agregaciones para responder.\n"
    "Reglas: usa consultas en inglés para buscar en los manuales. Máximo 1 herramienta por paso."
)


def _registrar_paginas(
    paso: int, herramienta: str, encontrados: list[dict], vistos: dict, observaciones: list[str],
) -> int:
    for doc in encontrados:
        vistos.setdefault((doc["manual"], doc["page"]), doc)
    resumen = ", ".join(f"{d['manual']} p.{d['page']}" for d in encontrados[:3])
    observaciones.append(f"Paso {paso} ({herramienta}): {len(encontrados)} páginas -> {resumen}")
    return len(encontrados)


def ejecutar_agente_busqueda(
    pregunta: str,
    embedder,
    url: str,
    indice: str,
    *,
    modelo_llm: str = MODELO_LOCAL,
    marca: str | None = None,
    modelo: str | None = None,
    anio: int | None = None,
    max_pasos: int = 4,
    k: int = 5,
) -> tuple[list[dict], list[dict], list[dict]]:
    """El LLM elige herramientas sobre Elasticsearch con límite de pasos y traza."""
    vistos: dict[tuple[str, int], dict] = {}
    agregaciones: list[dict] = []
    traza: list[dict] = []
    observaciones: list[str] = []
    contexto_coche = json.dumps({"marca": marca, "modelo": modelo, "anio": anio}, ensure_ascii=False)

    for paso in range(1, max_pasos + 1):
        obs_txt = "\n".join(observaciones) if observaciones else "Ninguna todavía."
        t0 = time.monotonic()
        decision = json.loads(llamar_llm(
            modelo_llm,
            [
                {"role": "system", "content": _SISTEMA_AGENTE},
                {"role": "user", "content": f"Pregunta: {pregunta}\nFiltro: {contexto_coche}\nPaso {paso}/{max_pasos}.\n{obs_txt}"},
            ],
            formato=_ESQUEMA_AGENTE,
            temperature=0,
            num_predict=220,
        ))
        herramienta = decision["herramienta"]
        motivo = decision.get("motivo", "")
        consulta_txt = (decision.get("consulta") or pregunta).strip()
        m_marca = decision.get("marca") if decision.get("marca") is not None else marca
        m_modelo = decision.get("modelo") if decision.get("modelo") is not None else modelo
        m_anio = decision.get("anio") if decision.get("anio") is not None else anio
        params = {
            k_p: v_p for k_p, v_p in {
                "consulta": consulta_txt, "marca": m_marca, "modelo": m_modelo, "anio": m_anio,
                "anio_desde": decision.get("anio_desde"), "anio_hasta": decision.get("anio_hasta"),
                "manual": decision.get("manual"), "agrupar_por": decision.get("agrupar_por"),
            }.items() if v_p is not None
        }

        if herramienta == "finalizar":
            traza.append({
                "paso": paso, "herramienta": "finalizar", "parametros": {},
                "motivo": motivo, "resultados": len(vistos),
                "duracion_ms": round((time.monotonic() - t0) * 1000, 1),
            })
            break

        try:
            if herramienta == "busqueda_semantica":
                n_res = _registrar_paginas(
                    paso, herramienta,
                    recuperar_documentos(consulta_txt, m_marca, m_modelo, m_anio, embedder, url, indice, k=k),
                    vistos, observaciones,
                )
            elif herramienta == "busqueda_palabras_clave":
                n_res = _registrar_paginas(
                    paso, herramienta,
                    buscar_palabras_clave(
                        consulta_txt, url, indice, marca=m_marca, modelo=m_modelo, anio=m_anio,
                        manual=decision.get("manual"), k=k,
                    ),
                    vistos, observaciones,
                )
            elif herramienta == "filtro_fecha_fuente":
                n_res = _registrar_paginas(
                    paso, herramienta,
                    buscar_por_fecha_fuente(
                        url, indice, marca=m_marca, modelo=m_modelo,
                        anio_desde=decision.get("anio_desde"), anio_hasta=decision.get("anio_hasta"),
                        manual=decision.get("manual"), texto=consulta_txt, k=k,
                    ),
                    vistos, observaciones,
                )
            elif herramienta == "agregacion_catalogo":
                agrupacion = decision.get("agrupar_por") or "year"
                res_agg = agregacion_catalogo(url, indice, marca=m_marca, agrupar_por=agrupacion)
                agregaciones.extend(res_agg)
                n_res = len(res_agg)
                observaciones.append(f"Paso {paso} (agregacion_catalogo {agrupacion}): {json.dumps(res_agg[:8], ensure_ascii=False)}")
            else:
                n_res = 0
                observaciones.append(f"Paso {paso}: herramienta desconocida {herramienta}")
        except (HTTPError, URLError, TimeoutError, ValueError) as error:
            n_res = 0
            observaciones.append(f"Paso {paso} ({herramienta}) error: {type(error).__name__}: {error}")

        traza.append({
            "paso": paso, "herramienta": herramienta, "parametros": params,
            "motivo": motivo, "resultados": n_res,
            "duracion_ms": round((time.monotonic() - t0) * 1000, 1),
        })

    if not vistos and not agregaciones and marca and modelo and anio is not None:
        t0 = time.monotonic()
        respaldo = recuperar_documentos(pregunta, marca, modelo, anio, embedder, url, indice, k=k, hibrida=True)
        _registrar_paginas(len(traza) + 1, "respaldo_hibrido", respaldo, vistos, observaciones)
        traza.append({
            "paso": len(traza) + 1, "herramienta": "respaldo_hibrido",
            "parametros": {"marca": marca, "modelo": modelo, "anio": anio},
            "motivo": "Respaldo automático al no obtener documentos en el bucle agéntico.",
            "resultados": len(respaldo), "duracion_ms": round((time.monotonic() - t0) * 1000, 1),
        })

    documentos = sorted(vistos.values(), key=lambda d: d.get("puntuacion") or 0.0, reverse=True)[:k]
    return documentos, traza, agregaciones
