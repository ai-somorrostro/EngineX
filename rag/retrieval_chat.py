import argparse
import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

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
        f"{doc['manual']} · PDF page {doc['page']}\n{doc['text']}" for doc in documentos
    )


def main():
    parser = argparse.ArgumentParser(description="Busca fragmentos de los manuales de EngineX.")
    parser.add_argument("--url", default="http://127.0.0.1:19200")
    parser.add_argument("--index", default="enginex-manuales")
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
            print(construir_contexto(documentos) or "No encontré ese manual. Revisa los datos del coche.")
    except (EOFError, KeyboardInterrupt):
        print()


if __name__ == "__main__":
    raise SystemExit(main())
