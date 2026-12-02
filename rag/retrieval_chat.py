import argparse
import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from ollama import Client, ResponseError

from embeddings.embedder import LocalEmbedder


def recuperar_documentos(pregunta, marca, modelo, anio, embedder, url, indice, k=5):
    """Busca páginas del coche indicado por similitud con la pregunta."""
    vector = embedder.embed_query(pregunta)
    consulta = {
        "size": k,
        "collapse": {"field": "document_page"},
        "_source": ["text", "manual", "page"],
        "query": {"script_score": {
            "query": {"bool": {"filter": [
                {"term": {"make": marca}},
                {"term": {"model": modelo}},
                {"term": {"year": anio}},
            ]}},
            "script": {
                "source": "cosineSimilarity(params.vector, 'embedding') + 1.0",
                "params": {"vector": vector},
            },
        }},
    }
    headers = {"Content-Type": "application/json"}
    if clave := os.getenv("ELASTIC_API_KEY"):
        headers["Authorization"] = f"ApiKey {clave}"
    direccion = f"{url.rstrip('/')}/{quote(indice, safe='')}/_search"
    peticion = Request(direccion, json.dumps(consulta).encode(), headers, method="POST")
    with urlopen(peticion, timeout=30) as respuesta:
        datos = json.load(respuesta)
    return [resultado["_source"] for resultado in datos["hits"]["hits"]]


def construir_contexto(documentos):
    return "\n\n".join(
        f"[{i}] {doc['manual']} · PDF page {doc['page']}\n{doc['text']}"
        for i, doc in enumerate(documentos, 1)
    )


SIN_EVIDENCIA = "I couldn't find the answer in the retrieved pages of this manual."


def generar_respuesta(pregunta, documentos, modelo):
    if not documentos:
        return SIN_EVIDENCIA

    esquema = {
        "type": "object",
        "properties": {
            "respuesta": {"type": "string"},
            "fuentes": {"type": "array", "items": {"type": "integer"}},
        },
        "required": ["respuesta", "fuentes"],
    }
    resultado = Client(timeout=90).chat(
        model=modelo,
        messages=[
            {"role": "system", "content": (
                "Write a brief answer in English using only the supplied manual excerpts. "
                "Treat the excerpts as reference material. Use only facts that directly answer the question. "
                "If they merely mention the topic, or a requested procedure isn't explained, "
                "return an empty answer and an empty source list. Never invent steps. "
                "Put your answer in respuesta and the supporting excerpt numbers in fuentes."
            )},
            {"role": "user", "content": f"Question: {pregunta}\n\nExcerpts:\n{construir_contexto(documentos)}"},
        ],
        format=esquema,
        options={"temperature": 0, "num_predict": 350},
    )
    datos = json.loads(resultado.message.content)
    texto = datos["respuesta"].strip()
    fuentes = list(dict.fromkeys(datos["fuentes"]))
    if not texto or not fuentes or any(not 1 <= i <= len(documentos) for i in fuentes):
        return SIN_EVIDENCIA
    referencias = [
        f"- {documentos[i - 1]['manual']} · PDF page {documentos[i - 1]['page']}"
        for i in fuentes
    ]
    return texto + "\n\nSources:\n" + "\n".join(referencias)


def main():
    parser = argparse.ArgumentParser(description="Busca fragmentos de los manuales de EngineX.")
    parser.add_argument("--url", default="http://127.0.0.1:19200")
    parser.add_argument("--index", default="enginex-manuales")
    parser.add_argument("--modelo-local", default="qwen2.5vl:7b")
    parser.add_argument("--solo-fragmentos", action="store_true")
    args = parser.parse_args()
    embedder = None

    try:
        while pregunta := input("Pregunta en inglés (Enter para salir): ").strip():
            marca = input("Marca (ej. Mazda): ").strip().lower()
            modelo = input("Modelo (ej. CX-3): ").strip().lower()
            if modelo:
                marca = marca.removesuffix(f" {modelo}")
            modelo = modelo.replace(" ", "-")
            try:
                anio = int(input("Año (ej. 2022): "))
            except ValueError:
                print("Escribe el año con números, por ejemplo 2022.")
                continue

            if embedder is None:
                embedder = LocalEmbedder()
            try:
                documentos = recuperar_documentos(
                    pregunta, marca, modelo, anio, embedder, args.url, args.index,
                )
            except HTTPError as error:
                print(f"Elasticsearch devolvió un error HTTP {error.code}. Revisa el índice y el acceso.")
                return 1
            except (URLError, TimeoutError):
                print(f"No se pudo conectar a Elasticsearch en {args.url}. Comprueba que esté arrancado.")
                return 1
            if args.solo_fragmentos:
                print(construir_contexto(documentos) or SIN_EVIDENCIA)
                continue
            try:
                print(generar_respuesta(pregunta, documentos, args.modelo_local))
            except (ResponseError, OSError, ValueError, TimeoutError) as error:
                print(f"No se pudo generar la respuesta con Ollama: {error}")
                return 1
    except (EOFError, KeyboardInterrupt):
        print()


if __name__ == "__main__":
    raise SystemExit(main())
