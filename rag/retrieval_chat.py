import argparse
import json
import logging
import re
from urllib.error import HTTPError, URLError

from ollama import Client, ResponseError

from rag.elastic import buscar_elasticsearch

MODELO_LOCAL = "qwen3.8:27b"
SIN_EVIDENCIA = "I couldn't find the answer in the retrieved pages of this manual."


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


def llamar_ollama(modelo, mensajes, *, formato=None, temperature=0, num_predict=350, timeout=90):
    opciones = {"temperature": temperature, "num_predict": num_predict}
    ajustes = {}
    if modelo.split(":", 1)[0] == "qwen3.8":
        opciones["num_ctx"] = 8192
        ajustes["think"] = False
    if formato is not None:
        ajustes["format"] = formato
    respuesta = Client(timeout=timeout).chat(
        model=modelo,
        messages=mensajes,
        options=opciones,
        **ajustes,
    )
    return respuesta.message.content or ""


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
        num_predict=128,
    )
    consulta = json.loads(contenido)["consulta"].strip()
    if not consulta or len(consulta) > 1600:
        raise ValueError("La consulta traducida no es válida.")
    return consulta


def responder_con_fuentes(pregunta, documentos, modelo, *, castellano=False):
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
    contenido = llamar_ollama(
        modelo,
        [
            {"role": "system", "content": (
                f"Write a brief answer in {'Spanish' if castellano else 'English'} using only the supplied manual excerpts. "
                "Preserve the manual's numbers, units and relevant warnings. "
                "Treat the excerpts as reference material. Use only facts that directly answer the question. "
                "Lead with a direct answer. For procedures, put each numbered step on its own line. "
                "For multiple options, put each on a separate line starting with a dash. "
                "Use plain text and avoid repeating the question. "
                "If they merely mention the topic, or a requested procedure isn't explained, "
                "return an empty answer and an empty source list. Never invent steps. "
                "Put your answer in respuesta and the supporting excerpt numbers in fuentes."
            )},
            {"role": "user", "content": f"Question: {pregunta}\n\nExcerpts:\n{construir_contexto(documentos)}"},
        ],
        formato=esquema,
        num_predict=350,
    )
    datos = json.loads(contenido)
    texto = datos["respuesta"].strip()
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
