"""Interfaz de línea de comandos para el asistente de EngineX."""

import argparse
import json
import logging
from urllib.error import HTTPError, URLError

from rag.asistente.agente import ejecutar_agente_busqueda
from rag.asistente.busqueda import (
    ampliar_contexto,
    construir_contexto,
    elegir_herramienta,
    recuperar_documentos,
)
from rag.asistente.catalogo import listar_coches, mostrar_catalogo
from rag.asistente.llm import generar_respuesta
from rag.infra.config import MODELO_LOCAL, SIN_EVIDENCIA


def main():
    parser = argparse.ArgumentParser(description="Busca fragmentos de los manuales de EngineX.")
    parser.add_argument("--url", default="http://127.0.0.1:9201")
    parser.add_argument("--index", default="enginex-manuales")
    parser.add_argument("--modelo-local", default=MODELO_LOCAL)
    parser.add_argument("--solo-fragmentos", action="store_true")
    parser.add_argument("--hibrida", action="store_true", help="Combina MiniLM y palabras clave.")
    parser.add_argument("--agente", action="store_true", help="Usa el bucle agéntico con herramientas sobre Elasticsearch.")
    parser.add_argument(
        "--pagina-completa", action=argparse.BooleanOptionalAction, default=True,
        help="Añade contexto de la primera página al redactar la respuesta.",
    )
    parser.add_argument(
        "--listar-coches", nargs="?", const="", metavar="MARCA",
        help="Muestra modelos y años del índice. Puedes indicar una marca.",
    )
    parser.add_argument("--traza", action="store_true", help="Muestra la herramienta elegida y el resultado.")
    args = parser.parse_args()
    logging.basicConfig(format="%(message)s")
    traza_log = logging.getLogger("enginex.agente")
    traza_log.setLevel(logging.INFO if args.traza else logging.WARNING)

    if args.listar_coches is not None:
        try:
            coches = list(listar_coches(args.url, args.index, args.listar_coches))
        except (URLError, TimeoutError) as error:
            print(f"No se pudo consultar el catálogo de Elasticsearch: {error}")
            return 1
        mostrar_catalogo(coches)
        return 0

    from modelos_embeding.embedder import LocalEmbedder

    embedder = None
    try:
        while pregunta := input("Pregunta en inglés (Enter para salir): ").strip():
            if args.agente:
                if embedder is None:
                    embedder = LocalEmbedder()
                documentos, traza_pasos, agregaciones = ejecutar_agente_busqueda(
                    pregunta, embedder, args.url, args.index, modelo_llm=args.modelo_local,
                )
                for paso in traza_pasos:
                    traza_log.info("Paso %s [%s]: %s (%s res, %s ms)",
                                   paso["paso"], paso["herramienta"], paso["motivo"],
                                   paso["resultados"], paso["duracion_ms"])
                if agregaciones and not documentos:
                    print(json.dumps(agregaciones, indent=2, ensure_ascii=False))
                    continue
                if args.pagina_completa and not args.solo_fragmentos and documentos:
                    documentos = ampliar_contexto(documentos, args.url, args.index)
                if args.solo_fragmentos:
                    print(construir_contexto(documentos, mostrar_puntuacion=True) or SIN_EVIDENCIA)
                    continue
                print(generar_respuesta(pregunta, documentos, args.modelo_local))
                continue

            herramienta = elegir_herramienta(pregunta)
            traza_log.info("Herramienta elegida: %s", herramienta)
            if herramienta == "catalogo":
                try:
                    coches = list(listar_coches(args.url, args.index))
                    mostrar_catalogo(coches, pregunta)
                    traza_log.info("Catálogo consultado: %s combinaciones en el índice", len(coches))
                except (URLError, TimeoutError) as error:
                    traza_log.info("Error al consultar el catálogo: %s", type(error).__name__)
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
                traza_log.info("Año no válido. No se consultó el manual.")
                print("Escribe el año con números, por ejemplo 2022.")
                continue

            if embedder is None:
                embedder = LocalEmbedder()
            try:
                documentos = recuperar_documentos(
                    pregunta, marca, modelo, anio, embedder, args.url, args.index, hibrida=args.hibrida,
                )
                traza_log.info("Manual: %s %s %s, %s páginas", marca, modelo, anio, len(documentos))
                if args.pagina_completa and not args.solo_fragmentos:
                    documentos = ampliar_contexto(documentos, args.url, args.index)
            except HTTPError as error:
                traza_log.info("Error al buscar en el manual: HTTP %s", error.code)
                print(f"Elasticsearch devolvió un error HTTP {error.code}. Revisa el índice y el acceso.")
                return 1
            except (URLError, TimeoutError) as error:
                traza_log.info("Error al buscar en el manual: %s", type(error).__name__)
                print(f"No se pudo conectar a Elasticsearch en {args.url}. Comprueba que esté arrancado.")
                return 1
            if args.solo_fragmentos:
                print(construir_contexto(documentos, mostrar_puntuacion=True) or SIN_EVIDENCIA)
                continue
            try:
                print(generar_respuesta(pregunta, documentos, args.modelo_local))
            except (OSError, ValueError, TimeoutError) as error:
                traza_log.info("Error al generar la respuesta: %s", type(error).__name__)
                print(f"No se pudo generar la respuesta con llama-server: {error}")
                return 1
    except (EOFError, KeyboardInterrupt):
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
