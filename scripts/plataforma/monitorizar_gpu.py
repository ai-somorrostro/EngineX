"""Publica una muestra real de cada GPU visible para EngineX mediante HTTPS."""
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
import socket
import ssl
import subprocess
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

FIELDS = (
    "index", "name", "uuid", "utilization.gpu", "memory.used", "memory.total",
    "temperature.gpu", "power.draw",
)


def number(value, kind=float):
    try:
        return kind(value.strip())
    except ValueError:
        return None


def collect():
    raw = subprocess.check_output(
        ["nvidia-smi", "--query-gpu=" + ",".join(FIELDS),
         "--format=csv,noheader,nounits"],
        text=True, timeout=12,
    )
    now = datetime.now(timezone.utc)
    for row in csv.reader(raw.splitlines(), skipinitialspace=True):
        if len(row) != len(FIELDS):
            raise ValueError("Formato inesperado de nvidia-smi")
        index, name, uuid, utilization, used, total, temperature, power = map(str.strip, row)
        usage, used, total = number(utilization), number(used, int), number(total, int)
        sample = {
            "@timestamp": now.isoformat(),
            "host": {"name": socket.gethostname()},
            "gpu": {
                "index": int(index), "name": name, "uuid": uuid,
                "label": f"GPU {index} - {name}",
                "utilization": {"pct": usage / 100 if usage is not None else None},
                "memory": {"used": {"mib": used, "pct": used / total if used is not None and total else None},
                           "total": {"mib": total}},
                "temperature": {"c": number(temperature)},
                "power": {"w": number(power)},
            },
        }
        doc_id = hashlib.sha256((uuid + now.isoformat()).encode()).hexdigest()
        yield f"enginex-gpu-metricas-{now:%Y.%m.%d}/_create/{doc_id}", sample


def publish():
    token = os.environ["GPU_METRICAS_API_KEY"]
    urls = os.environ["GPU_METRICAS_ES_URLS"].split(",")
    tls = ssl.create_default_context(cafile=os.environ["GPU_METRICAS_CA"])
    samples = list(collect())
    if not samples:
        raise RuntimeError("No hay GPUs visibles para el proceso")
    for path, sample in samples:
        for i, url in enumerate(urls):
            req = Request(url.rstrip("/") + "/" + path,
                          data=json.dumps(sample).encode(),
                          headers={"Authorization": "ApiKey " + token,
                                   "Content-Type": "application/json"},
                          method="PUT")
            try:
                with urlopen(req, context=tls, timeout=7) as response:
                    response.read()
                break
            except HTTPError as exc:
                if exc.code == 409:
                    break
                if exc.code not in {429, 502, 503, 504} or i == len(urls)-1:
                    raise RuntimeError(f"Elasticsearch HTTP {exc.code}") from exc
            except (URLError, TimeoutError, OSError):
                if i == len(urls)-1:
                    raise
    print(f"GPU: {len(samples)} muestras guardadas")


if __name__ == "__main__":
    publish()
