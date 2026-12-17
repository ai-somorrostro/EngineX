"""Guarda indicadores del centro sin credenciales, preguntas ni respuestas."""
from datetime import datetime, timezone
from pathlib import Path
import base64
import json
import os

import requests

ROOT = Path(__file__).resolve().parents[2]


def main():
    for line in (ROOT / ".env").read_text().splitlines():
        if line.strip() and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("'\""))
    env = os.environ
    ca = env["ES_CA_CERT"]
    es = env["ES_URL"].rstrip("/")
    kb = env["KIBANA_URL"].rstrip("/")
    if not all(s.startswith("https://") for s in (es, kb)):
        raise ValueError("Se necesita HTTPS en el centro")
    user = (env["KIBANA_USER"], env["KIBANA_LOGIN_PASSWORD"])

    def get(path, data=None, key=None, kibana=False):
        headers = {"kbn-xsrf": "true"} if kibana else {}
        if key:
            token = env[key]
            if ":" in token:
                token = base64.b64encode(token.encode()).decode()
            headers["Authorization"] = "ApiKey " + token
        r = requests.request("POST" if data is not None else "GET",
                             (kb if kibana else es) + "/" + path,
                             json=data, timeout=100, verify=ca, headers=headers,
                             auth=None if key else user)
        r.raise_for_status()
        return r.json()

    roles = {k: get("_security/_authenticate", key=k)["api_key"]["name"]
             for k in ("ELASTIC_API_KEY", "INDEXADOR_API_KEY", "DEV_API_KEY")}
    assert roles["ELASTIC_API_KEY"] == "enginex-asistente"
    assert roles["INDEXADOR_API_KEY"] == "enginex-indexador"
    idx = env["ELASTIC_INDEX"]
    field = get(idx + "/_mapping", key="INDEXADOR_API_KEY")[idx]["mappings"]["properties"]["text"]
    assert field["analyzer"] == "enginex_ingles"
    assert field["search_analyzer"] == "enginex_ingles_busqueda"
    view = get("_alias/enginex-historial")
    lifecycle = get("enginex-historial,enginex-scraping-errores-*,enginex-scraping-logs-*/_ilm/explain")["indices"]
    counts = {name: get(name + "/_count", key="DEV_API_KEY")["count"]
              for name in (idx, "enginex-historial", "enginex-historial-chats",
                           "enginex-catalogo", "enginex-documents", "enginex-scraping-logs-*",
                           "enginex-scraping-errores-*")}
    query = json.loads((ROOT / "docs/plataforma/consultas/04-manuales-prioridad-marca.json").read_text())["body"]
    query.update(size=0, aggs={"marcas": {"terms": {"field": "make"}}})
    brands = get(idx + "/_search", query, key="DEV_API_KEY")["aggregations"]["marcas"]["buckets"]
    summary = get("metricbeat-*/_search", {
        "size": 0, "query": {"range": {"@timestamp": {"gte": "now-5m"}}},
        "aggs": {"maquinas": {"terms": {"field": "host.name"},
                              "aggs": {"cpu_normalizada": {"avg": {"field": "system.cpu.total.norm.pct"}},
                                       "ultima": {"max": {"field": "@timestamp"}}}},
                 "nodos": {"terms": {"field": "elasticsearch.node.name"}}}})["aggregations"]
    rules = get("api/alerting/rules/_find?per_page=100", kibana=True)["data"]
    rules = [{"regla": r["name"], "habilitada": r["enabled"], "estado": r["execution_status"]["status"],
              "ultima": r["last_run"]["outcome"]} for r in rules if "enginex" in r["tags"]]
    fired = get("enginex-alertas/_search", {"size": 20, "sort": [{"@timestamp": "desc"}],
                                          "_source": ["rule_name", "@timestamp", "message"]})
    dashboards = get("api/saved_objects/_find?type=dashboard", kibana=True)["saved_objects"]
    api = requests.get("http://127.0.0.1:8000/chat/anios?marca=mazda&modelo=cx-5", timeout=60)
    api.raise_for_status()
    out = {"utc": datetime.now(timezone.utc).isoformat(), "cluster": get("_cluster/health"),
           "sin_credenciales": requests.get(es, verify=ca, timeout=10).status_code, "servicios": roles,
           "documentos": counts, "manuales_text": field, "consulta4": brands,
           "alias_preguntas": view, "ciclo_de_vida": {n: {k: v.get(k) for k in
           ("managed", "policy", "phase", "action", "step")} for n, v in lifecycle.items()},
           "ultimos_cinco_minutos": summary, "reglas": rules,
           "disparos": [h["_source"] for h in fired["hits"]["hits"]],
           "paneles": {d["attributes"]["title"]: d["id"] for d in dashboards
                       if d["attributes"]["title"].startswith("[ENGINEX]")},
           "api_cx5": {"estado": api.status_code, "anios": api.json()}}
    dest = ROOT / "docs/plataforma/evidencias/centro/estado.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n")
    print(dest, out["cluster"]["status"], counts, brands)
    assert out["sin_credenciales"] == 401 and len(rules) == 5 and len(out["paneles"]) == 3
    assert len(summary["maquinas"]["buckets"]) == 4 and len(summary["nodos"]["buckets"]) == 3
    assert all(v["managed"] and v["step"] != "ERROR" for v in lifecycle.values())


if __name__ == "__main__":
    main()
