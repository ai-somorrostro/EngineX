"""Fachada de compatibilidad hacia atrás; la implementación vive en `rag.asistente` y `rag.infra`."""

from rag.asistente.agente import ejecutar_agente_busqueda
from rag.asistente.busqueda import (
    ampliar_contexto,
    buscar,
    buscar_palabras_clave,
    buscar_por_fecha_fuente,
    combinar_resultados,
    construir_contexto,
    elegir_herramienta,
    recuperar_documentos,
)
from rag.asistente.catalogo import (
    agregacion_catalogo,
    listar_coches,
    manuales_del_modelo,
    mostrar_catalogo,
)
from rag.asistente.cli import main
from rag.asistente.llm import (
    consulta_en_ingles,
    descargar_modelo,
    generar_respuesta,
    interpretar_coche,
    llama_pid,
    llamar_llm,
    llamar_llm_con_metricas,
    llamar_ollama,
    parar_llama,
    precargar_modelo,
    responder_con_fuentes,
)
from rag.infra.config import (
    CUDART_DIR,
    LLAMA_DIR,
    LLAMA_URL,
    MMPROJ_LOCAL,
    MMPROJ_VISION,
    MODELO_LOCAL,
    MODELO_VISION,
    RAIZ_PROYECTO,
    SIN_EVIDENCIA,
)

__all__ = [
    "CUDART_DIR",
    "LLAMA_DIR",
    "LLAMA_URL",
    "MMPROJ_LOCAL",
    "MMPROJ_VISION",
    "MODELO_LOCAL",
    "MODELO_VISION",
    "RAIZ_PROYECTO",
    "SIN_EVIDENCIA",
    "agregacion_catalogo",
    "ampliar_contexto",
    "buscar",
    "buscar_palabras_clave",
    "buscar_por_fecha_fuente",
    "combinar_resultados",
    "construir_contexto",
    "consulta_en_ingles",
    "descargar_modelo",
    "ejecutar_agente_busqueda",
    "elegir_herramienta",
    "generar_respuesta",
    "interpretar_coche",
    "listar_coches",
    "llama_pid",
    "llamar_llm",
    "llamar_llm_con_metricas",
    "llamar_ollama",
    "main",
    "manuales_del_modelo",
    "mostrar_catalogo",
    "parar_llama",
    "precargar_modelo",
    "recuperar_documentos",
    "responder_con_fuentes",
]

if __name__ == "__main__":
    raise SystemExit(main())
