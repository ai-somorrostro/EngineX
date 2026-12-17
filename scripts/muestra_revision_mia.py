"""Prepara una revisión humana ciega del benchmark y calcula concordancia."""
import argparse
import csv
import json
from collections import Counter, defaultdict, deque
from pathlib import Path
from random import Random


def leer(ruta):
    with open(ruta, encoding="utf-8-sig", newline="") as fichero:
        return list(csv.DictReader(fichero))


def escribir(ruta, filas):
    with ruta.open("w", encoding="utf-8", newline="") as fichero:
        writer = csv.DictWriter(fichero, fieldnames=list(filas[0]))
        writer.writeheader()
        writer.writerows(filas)


def preparar(args):
    datos = leer(args.benchmark)
    grupos = defaultdict(list)
    for fila in datos:
        pregunta = fila.get("pregunta", "").strip()
        respuesta = fila.get("resp_" + args.modelo, "").strip()
        if pregunta and respuesta and fila.get("texto"):
            grupos[(fila["marca"], fila["modelo"], fila["anio"])].append(fila)
    random = Random(21)
    claves = sorted(grupos)
    random.shuffle(claves)
    for clave in claves:
        random.shuffle(grupos[clave])
    colas = deque(deque(grupos[clave]) for clave in claves)
    muestra = []
    while colas and len(muestra) < args.cantidad:
        grupo = colas.popleft()
        muestra.append(grupo.popleft())
        if grupo:
            colas.append(grupo)
    if not muestra:
        raise ValueError("No hay respuestas utilizables para ese modelo")
    revision, referencia = [], []
    for i, fila in enumerate(muestra, 1):
        id_caso = f"MIA-{i:03}"
        revision.append({"id":id_caso, "marca":fila["marca"], "modelo":fila["modelo"],
                         "anio":fila["anio"], "pregunta":fila["pregunta"], "contexto":fila["texto"],
                         "respuesta":fila["resp_" + args.modelo], "nota_humana":"", "motivo":""})
        for campo, valor in fila.items():
            sufijo = "_a_" + args.modelo + "_resp"
            if campo.startswith("eval_") and campo.endswith(sufijo) and valor in {"0","1","2"}:
                juez = campo[5:-len(sufijo)]
                if juez != args.modelo:
                    referencia.append({"id":id_caso, "juez":juez, "nota":valor})
    args.directorio.mkdir(parents=True, exist_ok=True)
    escribir(args.directorio / "revision.csv", revision)
    if referencia:
        escribir(args.directorio / "referencia.csv", referencia)
    print(f"{len(revision)} casos, {len(claves)} estratos disponibles, {len(referencia)} notas independientes")


def comparar(args):
    humano = {fila["id"]:fila["nota_humana"] for fila in leer(args.revision)
              if fila["nota_humana"] in {"0","1","2"}}
    pares = [fila for fila in leer(args.referencia) if fila["id"] in humano]
    if not pares:
        raise ValueError("Todavía no hay valoraciones humanas comparables")
    por_juez = defaultdict(Counter)
    for fila in pares:
        por_juez[fila["juez"]][(humano[fila["id"]],fila["nota"])] += 1
    for juez, matriz in por_juez.items():
        total = sum(matriz.values())
        acuerdo = sum(n for (humano, auto),n in matriz.items() if humano == auto)
        print(json.dumps({"juez":juez,"comparadas":total,"acuerdo":acuerdo/total,
                          "matriz_humana_automatica":{f"{h}/{a}":n for (h,a),n in matriz.items()}},
                         ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    acciones = parser.add_subparsers(dest="accion", required=True)
    preparar_cli = acciones.add_parser("preparar")
    preparar_cli.add_argument("--benchmark", type=Path, default=Path("modelos_chat/benchmark/datos.csv"))
    preparar_cli.add_argument("--modelo", required=True)
    preparar_cli.add_argument("--directorio", type=Path, required=True)
    preparar_cli.add_argument("--cantidad", type=int, default=24)
    comparar_cli = acciones.add_parser("comparar")
    comparar_cli.add_argument("revision", type=Path)
    comparar_cli.add_argument("referencia", type=Path)
    args = parser.parse_args()
    (preparar if args.accion == "preparar" else comparar)(args)


if __name__ == "__main__":
    main()
