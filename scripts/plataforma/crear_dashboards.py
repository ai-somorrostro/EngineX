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
        "customLabel": True,
        "operationType": "count",
        "params": {"emptyAsNull": True},
        "sourceField": "___records___",
    }


def metrica(cid: str, operacion: str, campo: str, etiqueta: str) -> dict:
    params: dict = {"emptyAsNull": True}
    if campo.endswith(".pct"):
        params["format"] = {"id": "percent"}
    if operacion == "percentile":
        params["percentile"] = 95
    return {
        "dataType": "number",
        "isBucketed": False,
        "label": etiqueta,
        "customLabel": True,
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
          metricas: list[tuple[str, str, str]], consulta: str = "",
          ancho_primera_columna: int | None = None) -> dict:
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

    if ancho_primera_columna is not None:
        viz_columnas[0]["width"] = ancho_primera_columna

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
                   desglose: tuple[str, str] | None = None, tipo: str = "line",
                   etiqueta_desglose: str = "Máquina e interfaz") -> dict:
    layer_id = id_unico(f"layer:{nombre}")
    columnas: dict = {}
    orden: list[str] = []
    eje_x = id_unico(f"col:{nombre}:fecha")
    columnas[eje_x] = histograma(eje_x, campo_fecha)
    orden.append(eje_x)

    eje_series = None
    if desglose:
        eje_series = id_unico(f"col:{nombre}:serie")
        dimension = terms(eje_series, desglose[0], etiqueta_desglose, size=50)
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
                "seriesType": tipo,
                "showGridlines": False,
                "xAccessor": eje_x,
            }
        ],
        "legend": {"isVisible": True, "layout": "list", "position": "bottom"},
        "preferredSeriesType": tipo,
        "title": titulo,
        "valueLabels": "hide",
    }
    if eje_series:
        visualizacion["layers"][0]["splitAccessor"] = eje_series
    return lente(nombre, titulo, data_view, "lnsXY", datos, visualizacion, consulta)


def metrica_unica(nombre: str, titulo: str, data_view: str,
                  operacion: str, campo: str, etiqueta: str, consulta: str = "") -> dict:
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
    return lente(nombre, titulo, data_view, "lnsMetric", datos, visualizacion, consulta)


def dashboard(nombre: str, titulo: str, descripcion: str, filas: list[list[dict]],
              desde: str) -> dict:
    panels: list[dict] = []
    refs: list[dict] = []
    y = 0
    for fila in filas:
        ancho = 48 // len(fila)
        altos = {"lnsMetric": 6, "lnsDatatable": 8, "lnsXY": 11}
        alto = max(altos[lente_obj["attributes"]["visualizationType"]] for lente_obj in fila)
        if len(fila) == 1 and fila[0]["attributes"]["visualizationType"] == "lnsDatatable":
            alto = 10
        for columna, lente_obj in enumerate(fila):
            panel_id = id_unico(f"panel:{nombre}:{lente_obj['id']}")
            configuracion = {}
            if lente_obj["id"] == id_unico("op-alertas"):
                configuracion["timeRange"] = {"from": "now-7d", "to": "now"}
            panels.append({
                "type": "vis",
                "embeddableConfig": configuracion,
                "panelIndex": panel_id,
                "gridData": {"x": columna * ancho, "y": y, "w": ancho, "h": alto, "i": panel_id},
            })
            refs.append({"id": lente_obj["id"], "name": f"{panel_id}:savedObjectRef", "type": "lens"})
        y += alto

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
            "timeRestore": True,
            "timeFrom": desde,
            "timeTo": "now",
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
        "op-alertas", "Disparos registrados · últimos 7 días", data_view,
        [("rule_name.keyword", "Regla"), ("alert_group.keyword", "Grupo")],
        [("count", "", "Avisos registrados")], ancho_primera_columna=285,
    )


def main() -> int:
    global KIBANA
    cargar_env()
    KIBANA = os.getenv("KIBANA_URL", KIBANA).rstrip("/")
    ca = os.getenv("KIBANA_CA_CERT") or os.getenv("ES_CA_CERT")
    if KIBANA.startswith("https://") and ca:
        os.environ["CURL_CA_BUNDLE"] = ca
        os.environ["SSL_CERT_FILE"] = ca
    vistas = columnas_data_views()
    requeridas = [
        "EngineX - Catálogo",
        "EngineX - Logs de scraping",
        "EngineX - Errores de scraping",
        "EngineX - Historial de preguntas",
        "EngineX - Conversaciones",
        "EngineX - Métricas",
        "EngineX - Alertas",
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

    eventos_modelo = 'modelo:* and http_status:* and not modelo:"listado"'
    lentes_datos = [
        [
            metrica_unica("datos-log-total", "Logs de modelos con estado HTTP",
                          logs, "count", "", "Logs", consulta=eventos_modelo),
            metrica_unica("datos-error-total", "Líneas rechazadas por el parser",
                          errores, "count", "", "Líneas"),
            metrica_unica("datos-catalogo-total", "Vehículos con marca y modelo",
                          catalogo, "count", "", "Vehículos",
                          consulta='make:* and model:* and not make:"" and not model:""'),
        ],
        [
            serie_temporal("datos-scraper-dia", "Ingesta de logs por fecha",
                           logs, "@timestamp", [("count", "", "Logs")],
                           consulta=eventos_modelo, tipo="bar"),
        ],
        [
            tabla("datos-scraper-http", "Respuesta HTTP y duración por scraper", logs,
                  [("scraper", "Scraper"), ("http_status", "HTTP")],
                  [("count", "", "Logs"), ("average", "duration_ms", "Duración media (ms)")],
                  consulta=eventos_modelo),
            tabla("datos-errores-fichero", "Líneas rechazadas por archivo", errores,
                  [("fichero", "Archivo")], [("count", "", "Líneas")],
                  ancho_primera_columna=480),
        ],
    ]

    lentes_operacion = [
        [
            tabla("op-cpu", "Uso de recursos por máquina", metricas,
                  [("host.name", "Máquina")],
                  [("average", "system.cpu.total.norm.pct", "CPU media normalizada"),
                   ("average", "system.memory.actual.used.pct", "Memoria media"),
                   ("max", "system.filesystem.used.pct", "Uso máximo de disco")],
                  consulta='metricset.name: ("cpu" or "memory" or "filesystem")'),
        ],
        [
            serie_temporal("op-red", "Velocidad de red por máquina (B/s)", metricas, "@timestamp",
                           [("counter_rate", "system.network.in.bytes", "Entrada (B/s)"),
                            ("counter_rate", "system.network.out.bytes", "Salida (B/s)")],
                           consulta='event.dataset:"system.network" and not system.network.name:"lo"',
                           desglose=("host.name", "system.network.name")),
        ],
        [
            tabla("op-nodos", "Nodos de Elasticsearch con muestras", metricas,
                  [("elasticsearch.node.name", "Nodo")], [("count", "", "Muestras en el periodo")],
                  consulta='metricset.name:"node_stats"'),
            tabla_alertas(vistas["EngineX - Alertas"]),
        ],
    ]

    if "EngineX - GPU" in vistas:
        gpu = vistas["EngineX - GPU"]
        lentes_operacion[1:1] = [
            [
                tabla("op-gpu", "GPU NVIDIA - uso, VRAM, temperatura y potencia", gpu,
                      [("gpu.label", "GPU")],
                      [("average", "gpu.utilization.pct", "GPU media"),
                       ("average", "gpu.memory.used.pct", "VRAM media"),
                       ("max", "gpu.memory.total.mib", "VRAM total (MiB)"),
                       ("max", "gpu.temperature.c", "Temperatura máx. (°C)"),
                       ("average", "gpu.power.w", "Potencia media (W)")],
                      ancho_primera_columna=260),
            ],
            [
                serie_temporal("op-gpu-tiempo", "Utilización de GPU y VRAM (%)", gpu, "@timestamp",
                               [("average", "gpu.utilization.pct", "GPU"),
                                ("average", "gpu.memory.used.pct", "VRAM")],
                               desglose=("host.name", "gpu.label"), etiqueta_desglose="Equipo y GPU"),
            ],
        ]

    lentes_chatbot = [
        [
            metrica_unica("chat-total", "Preguntas registradas",
                          historial, "count", "", "Preguntas"),
            metrica_unica("chat-conversaciones-total", "Conversaciones actualizadas",
                          conversaciones, "count", "", "Conversaciones"),
            metrica_unica("chat-tiempo-p95", "Tiempo de respuesta · P95 (ms)", historial,
                          "percentile", "tiempo_respuesta_ms", "P95 (ms)"),
        ],
        [
            serie_temporal("chat-consultas-dia", "Preguntas por fecha", historial, "fecha",
                           [("count", "", "Preguntas")], tipo="bar"),
            serie_temporal("chat-conversaciones-dia", "Conversaciones por fecha de actualización",
                           conversaciones, "fecha", [("count", "", "Conversaciones")], tipo="bar"),
        ],
        [
            tabla("chat-marcas", "Marcas más consultadas", historial,
                  [("marca_normalizada", "Marca")], [("count", "", "Preguntas")],
                  consulta="marca_normalizada:*"),
            tabla("chat-estado", "Resultado de las respuestas", historial,
                  [("estado", "Estado")], [("count", "", "Preguntas")]),
        ],
    ]

    objetos = [lente_obj for filas in (lentes_datos, lentes_operacion, lentes_chatbot)
               for fila in filas for lente_obj in fila]
    dashboards = [
        dashboard("datos", "[ENGINEX] Ingesta y catálogo",
                  "Logs del scraper con estado HTTP, duración, rechazos de formato y tamaño del catálogo.",
                  lentes_datos, "now-30d"),
        dashboard("operacion", "[ENGINEX] Operación",
                  "CPU normalizada, memoria, disco, GPU NVIDIA, VRAM, velocidad de red, nodos y alertas.",
                  lentes_operacion, "now-15m"),
        dashboard("chatbot", "[ENGINEX] Chatbot",
                  "Preguntas y conversaciones por separado, latencia, marcas y resultados de las respuestas.",
                  lentes_chatbot, "now-30d"),
    ]

    importar(objetos + dashboards)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
