#!/usr/bin/env python3
"""Crea los dashboards [ENGINEX] con sus visualizaciones Lens.

Usa la API de saved objects de Kibana, así que no hace falta construir los
paneles a mano. Es idempotente: los ids se derivan con uuid5 del nombre, de modo
que cada ejecución sobrescribe los mismos objetos.

Uso:
    python3 scripts/plataforma/crear_dashboards.py

Variables:
    KIBANA_URL       por defecto http://127.0.0.1:5601
    KIBANA_USER      usuario si la seguridad está activada
    KIBANA_LOGIN_PASSWORD (o KIBANA_PASSWORD si no se define)
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import urllib.request
import uuid
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
KIBANA = os.getenv("KIBANA_URL", "http://127.0.0.1:5601").rstrip("/")
ESPACIO = uuid.NAMESPACE_URL


def cargar_env() -> None:
    fichero = RAIZ / ".env"
    if not fichero.is_file():
        return
    for linea in fichero.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        os.environ.setdefault(clave.strip(), valor.strip().strip('"').strip("'"))


def peticion(metodo: str, ruta: str) -> dict:
    req = urllib.request.Request(f"{KIBANA}{ruta}", method=metodo)
    req.add_header("kbn-xsrf", "true")
    usuario = os.getenv("KIBANA_USER")
    if usuario:
        import base64

        contrasena = os.getenv("KIBANA_LOGIN_PASSWORD", os.getenv("KIBANA_PASSWORD", ""))
        token = base64.b64encode(f"{usuario}:{contrasena}".encode()).decode()
        req.add_header("Authorization", f"Basic {token}")
    with urllib.request.urlopen(req, timeout=30) as respuesta:
        return json.load(respuesta)


def id_unico(nombre: str) -> str:
    return str(uuid.uuid5(ESPACIO, f"enginex-dashboard:{nombre}"))


def columnas_data_views() -> dict[str, str]:
    datos = peticion("GET", "/api/data_views")
    return {vista.get("name") or vista["title"]: vista["id"] for vista in datos["data_view"]}


def terms(cid: str, campo: str, etiqueta: str, size: int = 10,
          ordenar_por: str | None = None, direccion: str = "desc") -> dict:
    orden = {"columnId": ordenar_por, "type": "column"} if ordenar_por else {"type": "alphabetical"}
    return {
        "dataType": "string",
        "isBucketed": True,
        "label": etiqueta,
        "customLabel": True,
        "operationType": "terms",
        "params": {
            "exclude": [],
            "excludeIsRegex": False,
            "include": [],
            "includeIsRegex": False,
            "missingBucket": False,
            "orderBy": orden,
            "orderDirection": direccion,
            "otherBucket": False,
            "parentFormat": {"id": "terms"},
            "size": size,
        },
        "sourceField": campo,
    }


def count(cid: str, etiqueta: str = "Count of records") -> dict:
    return {
        "dataType": "number",
        "isBucketed": False,
        "label": etiqueta,
        "operationType": "count",
        "params": {"emptyAsNull": True},
        "sourceField": "___records___",
    }


def metrica(cid: str, operacion: str, campo: str, etiqueta: str) -> dict:
    params: dict = {"emptyAsNull": True}
    if campo == "system.cpu.total.norm.pct":
        params["format"] = {"id": "percent"}
    if operacion == "percentile":
        params["percentile"] = 95
    return {
        "dataType": "number",
        "isBucketed": False,
        "label": etiqueta,
        "operationType": operacion,
        "params": params,
        "sourceField": campo,
    }


def histograma(cid: str, campo: str) -> dict:
    return {
        "dataType": "date",
        "isBucketed": True,
        "label": campo,
        "operationType": "date_histogram",
        "params": {"dropPartials": False, "includeEmptyRows": False, "interval": "auto"},
        "sourceField": campo,
    }


def capa(layer_id: str, columnas: dict, orden: list[str], data_view: str) -> dict:
    return {
        "layerId": layer_id,
        "datos": {
            "columnOrder": orden,
            "columns": columnas,
            "ignoreGlobalFilters": False,
            "incompleteColumns": {},
            "indexPatternId": data_view,
            "sampling": 1,
        },
    }


def lente(nombre: str, titulo: str, data_view: str, tipo: str, capa_datos: dict,
          visualizacion: dict, consulta: str = "") -> dict:
    layer_id = capa_datos["layerId"]
    datos = capa_datos["datos"]
    return {
        "id": id_unico(nombre),
        "type": "lens",
        "attributes": {
            "title": titulo,
            "description": "",
            "visualizationType": tipo,
            "state": {
                "adHocDataViews": {},
                "datasourceStates": {
                    "formBased": {"layers": {layer_id: datos}},
                    "indexpattern": {"layers": {}},
                    "textBased": {"layers": {}},
                },
                "filters": [],
                "internalReferences": [],
                "query": {"language": "kuery", "query": consulta},
                "visualization": visualizacion,
            },
            "version": 2,
        },
        "references": [
            {
                "id": data_view,
                "name": f"indexpattern-datasource-layer-{layer_id}",
                "type": "index-pattern",
            }
        ],
        "coreMigrationVersion": "8.8.0",
        "typeMigrationVersion": "10.1.0",
    }


def tabla(nombre: str, titulo: str, data_view: str, campos: list[tuple[str, str]],
          metricas: list[tuple[str, str, str]], consulta: str = "") -> dict:
    layer_id = id_unico(f"layer:{nombre}")
    columnas: dict = {}
    orden: list[str] = []
    viz_columnas: list[dict] = []

    for indice, (campo, etiqueta) in enumerate(campos):
        cid = id_unico(f"col:{nombre}:term:{indice}")
        columnas[cid] = terms(cid, campo, etiqueta)
        orden.append(cid)
        viz_columnas.append({"columnId": cid, "isMetric": False, "isTransposed": False})

    for indice, (operacion, campo, etiqueta) in enumerate(metricas):
        cid = id_unico(f"col:{nombre}:met:{indice}")
        columnas[cid] = (count(cid, etiqueta) if operacion == "count"
                         else metrica(cid, operacion, campo, etiqueta))
        orden.append(cid)
        viz_columnas.append({"columnId": cid, "isMetric": True, "isTransposed": False})

    # El primer terms ordena por la primera métrica para que salga lo más frecuente.
    primer_terms = next((cid for cid in orden if columnas[cid]["operationType"] == "terms"), None)
    primer_metrica = next((cid for cid in orden if columnas[cid]["isBucketed"] is False), None)
    if primer_terms and primer_metrica:
        columnas[primer_terms]["params"]["orderBy"] = {"columnId": primer_metrica, "type": "column"}

    datos = capa(layer_id, columnas, orden, data_view)
    visualizacion = {
        "columns": viz_columnas,
        "layerId": layer_id,
        "layerType": "data",
        "showRowNumbers": True,
    }
    return lente(nombre, titulo, data_view, "lnsDatatable", datos, visualizacion, consulta)


def serie_temporal(nombre: str, titulo: str, data_view: str, campo_fecha: str,
                   metricas: list[tuple[str, str, str]], consulta: str = "",
                   desglose: tuple[str, str] | None = None) -> dict:
    layer_id = id_unico(f"layer:{nombre}")
    columnas: dict = {}
    orden: list[str] = []
    eje_x = id_unico(f"col:{nombre}:fecha")
    columnas[eje_x] = histograma(eje_x, campo_fecha)
    orden.append(eje_x)

    eje_series = None
    if desglose:
        eje_series = id_unico(f"col:{nombre}:serie")
        dimension = terms(eje_series, desglose[0], "Máquina e interfaz", size=50)
        dimension["params"].update(secondaryFields=[desglose[1]], otherBucket=False,
                                   parentFormat={"id": "multi_terms"})
        columnas[eje_series] = dimension
        orden.append(eje_series)

    accessors: list[str] = []
    for indice, (operacion, campo, etiqueta) in enumerate(metricas):
        cid = id_unico(f"col:{nombre}:met:{indice}")
        if operacion == "counter_rate":
            origen = id_unico(f"col:{nombre}:contador:{indice}")
            columnas[origen] = metrica(origen, "max", campo, campo)
            columnas[cid] = {
                "dataType": "number", "isBucketed": False, "label": etiqueta,
                "customLabel": True, "operationType": "counter_rate",
                "references": [origen], "scale": "ratio", "timeScale": "s",
            }
            orden.extend((cid, origen))
        else:
            columnas[cid] = (count(cid, etiqueta) if operacion == "count"
                             else metrica(cid, operacion, campo, etiqueta))
            orden.append(cid)
        accessors.append(cid)

    datos = capa(layer_id, columnas, orden, data_view)
    visualizacion = {
        "axisTitlesVisibilitySettings": {"x": False, "yLeft": True, "yRight": True},
        "layers": [
            {
                "accessors": accessors,
                "colorMapping": {
                    "assignments": [],
                    "colorMode": {"type": "categorical"},
                    "paletteId": "default",
                    "specialAssignments": [
                        {"color": {"type": "loop"}, "rules": [{"type": "other"}], "touched": False}
                    ],
                },
                "layerId": layer_id,
                "layerType": "data",
                "position": "top",
                "seriesType": "line",
                "showGridlines": False,
                "xAccessor": eje_x,
            }
        ],
        "legend": {"isVisible": True, "layout": "list", "position": "bottom"},
        "preferredSeriesType": "line",
        "title": "Empty XY chart",
        "valueLabels": "hide",
    }
    if eje_series:
        visualizacion["layers"][0]["splitAccessor"] = eje_series
    return lente(nombre, titulo, data_view, "lnsXY", datos, visualizacion, consulta)


def metrica_unica(nombre: str, titulo: str, data_view: str,
                  operacion: str, campo: str, etiqueta: str) -> dict:
    layer_id = id_unico(f"layer:{nombre}")
    cid = id_unico(f"col:{nombre}:met")
    columnas = {cid: (count(cid, etiqueta) if operacion == "count"
                      else metrica(cid, operacion, campo, etiqueta))}
    datos = capa(layer_id, columnas, [cid], data_view)
    visualizacion = {
        "density": "default",
        "layerId": layer_id,
        "layerType": "data",
        "metricAccessor": cid,
        "primaryAlign": "right",
        "primaryPosition": "bottom",
        "secondaryAlign": "right",
        "titlesTextAlign": "left",
    }
    return lente(nombre, titulo, data_view, "lnsMetric", datos, visualizacion)


def dashboard(nombre: str, titulo: str, descripcion: str, lentes: list[dict],
              columnas: int = 2) -> dict:
    panels: list[dict] = []
    refs: list[dict] = []
    for indice, lente_obj in enumerate(lentes):
        panel_id = id_unico(f"panel:{nombre}:{lente_obj['id']}")
        x = (indice % columnas) * 24
        y = (indice // columnas) * 15
        panels.append({
            "type": "vis",
            "embeddableConfig": {},
            "panelIndex": panel_id,
            "gridData": {"x": x, "y": y, "w": 24, "h": 15, "i": panel_id},
        })
        if nombre == "operacion" and lente_obj.get("attributes", {}).get("title") == "Alertas disparadas":
            panels[-1]["embeddableConfig"]["timeRange"] = {"from": "now-7d", "to": "now"}
        refs.append({"id": lente_obj["id"], "name": f"{panel_id}:savedObjectRef", "type": "lens"})

    return {
        "id": id_unico(f"dashboard:{nombre}"),
        "type": "dashboard",
        "attributes": {
            "title": titulo,
            "description": descripcion,
            "panelsJSON": json.dumps(panels, separators=(",", ":")),
            "optionsJSON": json.dumps({
                "autoApplyFilters": True,
                "hidePanelBorders": False,
                "hidePanelTitles": False,
                "syncColors": False,
                "syncCursor": True,
                "syncTooltips": False,
                "useMargins": True,
            }, separators=(",", ":")),
            "pinned_panels": {"panels": {}},
            "timeRestore": False,
            "kibanaSavedObjectMeta": {
                "searchSourceJSON": json.dumps({"query": {"query": "", "language": "kuery"}},
                                               separators=(",", ":")),
            },
        },
        "references": refs,
        "coreMigrationVersion": "8.8.0",
        "typeMigrationVersion": "10.3.0",
    }


def importar(objetos: list[dict]) -> None:
    if not objetos:
        return
    with tempfile.NamedTemporaryFile("w", suffix=".ndjson", delete=False, encoding="utf-8") as fichero:
        for objeto in objetos:
            fichero.write(json.dumps(objeto, separators=(",", ":")) + "\n")
        ruta = fichero.name

    comando = [
        "curl", "-sS", "-X", "POST",
        f"{KIBANA}/api/saved_objects/_import?overwrite=true",
        "-H", "kbn-xsrf: true",
        "-F", f"file=@{ruta}",
    ]
    usuario = os.getenv("KIBANA_USER")
    if usuario:
        contrasena = os.getenv("KIBANA_LOGIN_PASSWORD", os.getenv("KIBANA_PASSWORD", ""))
        comando += ["-u", f"{usuario}:{contrasena}"]
    salida = subprocess.run(comando, check=True, capture_output=True, text=True).stdout
    resultado = json.loads(salida)
    if not resultado.get("success"):
        print(salida, file=sys.stderr)
        raise SystemExit(1)
    for exito in resultado.get("successResults", []):
        print(f"OK  {exito['type']:<10} {exito['meta']['title']}")


def tabla_alertas(data_view: str) -> dict:
    return tabla(
        "op-alertas", "Alertas disparadas", data_view,
        [("rule_name.keyword", "Regla"), ("alert_group.keyword", "Grupo")],
        [("count", "", "Avisos registrados")],
    )


def main() -> int:
    cargar_env()
    vistas = columnas_data_views()
    requeridas = [
        "EngineX - Catálogo",
        "EngineX - Logs de scraping",
        "EngineX - Errores de scraping",
        "EngineX - Historial de preguntas",
        "EngineX - Conversaciones",
        "EngineX - Métricas",
    ]
    faltan = [nombre for nombre in requeridas if nombre not in vistas]
    if faltan:
        print("Faltan data views: " + ", ".join(faltan), file=sys.stderr)
        print("Ejecuta antes scripts/plataforma/crear_data_views.sh.", file=sys.stderr)
        return 1

    catalogo = vistas["EngineX - Catálogo"]
    logs = vistas["EngineX - Logs de scraping"]
    errores = vistas["EngineX - Errores de scraping"]
    historial = vistas["EngineX - Historial de preguntas"]
    conversaciones = vistas["EngineX - Conversaciones"]
    metricas = vistas["EngineX - Métricas"]

    lentes_datos = [
        tabla("datos-marcas", "Vehículos por marca", catalogo,
              [("make", "Marca")], [("count", "", "Vehículos")]),
        tabla("datos-combustible", "Vehículos por combustible", catalogo,
              [("engineFuelType", "Combustible")], [("count", "", "Vehículos")],
              consulta="engineFuelType:*"),
        tabla("datos-carroceria", "Potencia media por carrocería", catalogo,
              [("bodyType", "Carrocería")], [("average", "enginePowerBhp", "Potencia media (CV)")],
              consulta="bodyType:*"),
        serie_temporal("datos-scraper-dia", "Ejecuciones del scraper por día", logs, "@timestamp",
                       [("count", "", "Líneas")]),
        serie_temporal("datos-scraper-filas", "Filas y errores por día", logs, "@timestamp",
                       [("sum", "filas", "Filas"), ("sum", "errores", "Errores")]),
        tabla("datos-errores-fichero", "Errores de scraping por fichero", errores,
              [("fichero", "Fichero")], [("count", "", "Errores")]),
    ]

    lentes_operacion = [
        tabla("op-cpu", "CPU media por VM", metricas,
              [("host.name", "Máquina")], [("average", "system.cpu.total.norm.pct", "CPU media")],
              consulta='metricset.name:"cpu" and system.cpu.total.norm.pct:*'),
        tabla("op-memoria", "Memoria usada por VM", metricas,
              [("host.name", "Máquina")], [("average", "system.memory.actual.used.pct", "Memoria usada")],
              consulta='metricset.name:"memory"'),
        tabla("op-disco", "Disco usado por VM", metricas,
              [("host.name", "Máquina")], [("average", "system.filesystem.used.pct", "Disco usado")],
              consulta='metricset.name:"filesystem"'),
        serie_temporal("op-red", "Velocidad de red por interfaz", metricas, "@timestamp",
                       [("counter_rate", "system.network.in.bytes", "Entrada (B/s)"),
                        ("counter_rate", "system.network.out.bytes", "Salida (B/s)")],
                       consulta='event.dataset:"system.network"',
                       desglose=("host.name", "system.network.name")),
        tabla("op-nodos", "Nodos de Elasticsearch", metricas,
              [("elasticsearch.node.name", "Nodo")], [("count", "", "Muestras")],
              consulta='metricset.name:"node_stats"'),
    ]

    if "EngineX - Alertas" in vistas:
        lentes_operacion.append(tabla_alertas(vistas["EngineX - Alertas"]))

    lentes_chatbot = [
        metrica_unica("chat-tiempo-medio", "Tiempo medio de respuesta", historial,
                      "average", "tiempo_respuesta_ms", "Media (ms)"),
        metrica_unica("chat-tiempo-p95", "Percentil 95 de respuesta", historial,
                      "percentile", "tiempo_respuesta_ms", "P95 (ms)"),
        serie_temporal("chat-consultas-dia", "Preguntas por día", historial, "fecha",
                       [("count", "", "Preguntas")]),
        serie_temporal("chat-conversaciones-dia", "Conversaciones por fecha de actualización",
                       conversaciones, "fecha", [("count", "", "Conversaciones")]),
        tabla("chat-estado", "Preguntas por estado", historial,
              [("estado", "Estado")], [("count", "", "Preguntas")]),
        tabla("chat-marcas", "Marcas más consultadas", historial,
              [("marca_normalizada", "Marca")], [("count", "", "Preguntas")],
              consulta="marca_normalizada:*"),
        tabla("chat-modelos", "Modelos más consultados", historial,
              [("modelo", "Modelo")], [("count", "", "Preguntas")], consulta="modelo:*"),
        tabla("chat-preguntas", "Preguntas más frecuentes", historial,
              [("pregunta.keyword", "Pregunta")], [("count", "", "Preguntas")]),
    ]

    objetos = lentes_datos + lentes_operacion + lentes_chatbot
    dashboards = [
        dashboard("datos", "[ENGINEX] Datos",
                  "Catálogo, ejecuciones del scraper y errores.", lentes_datos),
        dashboard("operacion", "[ENGINEX] Operación",
                  "CPU, memoria, disco, red y nodos de Elasticsearch.", lentes_operacion),
        dashboard("chatbot", "[ENGINEX] Chatbot",
                  "Uso del asistente: preguntas, marcas, modelos y tiempos.",
                  lentes_chatbot),
    ]

    print("== Importando visualizaciones ==")
    importar(objetos)
    print("== Importando dashboards ==")
    importar(dashboards)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
