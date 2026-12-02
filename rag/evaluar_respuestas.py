import argparse

from embeddings.embedder import LocalEmbedder
from rag.retrieval_chat import (
    MODELO_LOCAL,
    SIN_EVIDENCIA,
    ampliar_contexto,
    generar_respuesta,
    recuperar_documentos,
)

# Pregunta, marca, modelo, año y página esperada. None indica falta de evidencia.
PREGUNTAS = [
    ("What does the TPMS monitor in the Mazda CX-30?", "mazda", "cx-30", 2026, 219),
    ("How do I turn on the heated steering wheel in the Mazda CX-30?", "mazda", "cx-30", 2026, 364),
    ("What stops children from opening a Mazda CX-3 rear door from the inside?", "mazda", "cx-3", 2022, 99),
    ("What should I watch out for when refilling Audi A3 windshield washer fluid in winter?", "audi", "a3", 2026, 306),
    ("What does cruise control do in the Audi A3?", "audi", "a3", 2026, 170),
    ("Can several Audi Q4 e-tron charging timers be active at the same time?", "audi", "q4-e-tron", 2026, 120),
    ("How can I change the brakes on the Mazda CX-30?", "mazda", "cx-30", 2026, None),
    ("What is the current resale price of my Mazda CX-30?", "mazda", "cx-30", 2026, None),
]


def main():
    parser = argparse.ArgumentParser(description="Prueba respuestas y citas de Antonio Lobato.")
    parser.add_argument("--url", default="http://127.0.0.1:9201")
    parser.add_argument("--index", default="enginex-manuales")
    parser.add_argument("--modelo-local", default=MODELO_LOCAL)
    parser.add_argument("--hibrida", action="store_true")
    parser.add_argument("--pagina-completa", action="store_true")
    args = parser.parse_args()
    embedder = LocalEmbedder()
    paginas_encontradas = citas = sin_evidencia = con_respuesta = sin_respuesta = no_indexados = 0

    for pregunta, marca, modelo, anio, pagina in PREGUNTAS:
        documentos = recuperar_documentos(pregunta, marca, modelo, anio, embedder, args.url, args.index, hibrida=args.hibrida)
        if not documentos:
            no_indexados += 1
            print(f"\n{pregunta}\nSin fragmentos para el coche indicado.", flush=True)
            continue
        if args.pagina_completa:
            documentos = ampliar_contexto(documentos, args.url, args.index)
        respuesta = generar_respuesta(pregunta, documentos, args.modelo_local)
        paginas = [doc["page"] for doc in documentos]
        print(f"\n{pregunta}\nPáginas recuperadas: {paginas}", flush=True)
        if pagina is None:
            sin_respuesta += 1
            abstencion = respuesta == SIN_EVIDENCIA
            sin_evidencia += abstencion
            print(f"Reconoce falta de evidencia: {'sí' if abstencion else 'no'}")
        else:
            con_respuesta += 1
            paginas_encontradas += pagina in paginas
            fuentes = respuesta.split("\nSources:\n")[-1].splitlines()
            cita = any(linea.endswith(f" · PDF page {pagina}") for linea in fuentes)
            citas += cita
            print(f"Página esperada: {pagina} | Citada: {'sí' if cita else 'no'}")
        print(respuesta, flush=True)

    print(f"\nRecuperación de la página esperada: {paginas_encontradas}/{con_respuesta}")
    print(f"Cita de la página esperada: {citas}/{con_respuesta}")
    print(f"Reconoce falta de evidencia: {sin_evidencia}/{sin_respuesta}")
    print(f"Casos sin fragmentos para el coche: {no_indexados}/{len(PREGUNTAS)}")


if __name__ == "__main__":
    main()
