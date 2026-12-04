#!/usr/bin/env python3
"""Etiquetador web sencillo para marcar imágenes como útiles ('si') o decorativas ('no')."""

import csv
import json
import mimetypes
import random
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import unquote

BASE_DIR = Path(__file__).resolve().parent
IMG_DIR = BASE_DIR / "data" / "images"
IMG_ROOT = IMG_DIR.resolve()
CSV_PATH = BASE_DIR / "data" / "etiquetas.csv"
EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
COLUMNAS = ["imagen", "importante", "marca", "modelo"]

LOCK = threading.Lock()
PENDIENTES: list[Path] = []

HTML = """<!doctype html>
<meta charset="utf-8">
<body style="margin:0;background:#111;color:#eee;font-family:sans-serif;display:flex;flex-direction:column;height:100vh;align-items:center;justify-content:center">
  <div id="info" style="margin:8px"></div>
  <img id="img" style="width:90vw;height:78vh;object-fit:contain">
  <div style="margin:12px;display:flex;gap:12px">
    <button onclick="votar('si')" style="padding:8px 18px;font-size:16px;cursor:pointer">Sí, útil (S)</button>
    <button onclick="votar('no')" style="padding:8px 18px;font-size:16px;cursor:pointer">No, decorativa (N)</button>
  </div>
  <script>
    let actual = null;
    let enviando = false;

    async function cargarSiguiente() {
      const data = await fetch('/next').then(r => r.json());
      actual = data.rel;
      info.textContent = actual ? `${actual} (quedan ${data.left})` : '¡Terminado!';
      img.src = actual ? '/img/' + encodeURIComponent(actual) : '';
    }

    async function votar(val) {
      if (!actual || enviando) return;
      enviando = true;
      try {
        await fetch('/vote', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({rel: actual, val}),
        });
        await cargarSiguiente();
      } finally {
        enviando = false;
      }
    }

    addEventListener('keydown', e => {
      const k = e.key.toLowerCase();
      if (k === 's') votar('si');
      if (k === 'n') votar('no');
    });

    cargarSiguiente();
  </script>
</body>"""


def cargar_pendientes() -> list[Path]:
    if not CSV_PATH.exists() or CSV_PATH.stat().st_size == 0:
        CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
        with CSV_PATH.open("w", newline="", encoding="utf-8") as f:
            csv.DictWriter(f, fieldnames=COLUMNAS).writeheader()
        etiquetadas = set()
    else:
        with CSV_PATH.open(newline="", encoding="utf-8") as f:
            etiquetadas = {
                Path(r["marca"], r["modelo"], r["imagen"]).as_posix()
                for r in csv.DictReader(f)
                if r.get("imagen") and r.get("marca") and r.get("modelo")
            }

    pendientes = [
        p for p in IMG_DIR.rglob("*")
        if p.suffix.lower() in EXTS and p.relative_to(IMG_DIR).as_posix() not in etiquetadas
    ]
    random.shuffle(pendientes)
    return pendientes


def guardar_voto(rel_str: str, val: str) -> None:
    with LOCK:
        if not PENDIENTES or PENDIENTES[0].relative_to(IMG_DIR).as_posix() != rel_str:
            return
        rel = PENDIENTES.pop(0).relative_to(IMG_DIR)
        fila = {
            "imagen": rel.name,
            "importante": val,
            "marca": rel.parts[0],
            "modelo": "/".join(rel.parts[1:-1]),
        }
        with CSV_PATH.open("a", newline="", encoding="utf-8") as f:
            csv.DictWriter(f, fieldnames=COLUMNAS).writerow(fila)


class EtiquetadorHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def responder(self, status: int, tipo: str, cuerpo: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", tipo)
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_GET(self):
        if self.path == "/":
            self.responder(200, "text/html; charset=utf-8", HTML.encode("utf-8"))
        elif self.path == "/next":
            with LOCK:
                rel = PENDIENTES[0].relative_to(IMG_DIR).as_posix() if PENDIENTES else None
                left = len(PENDIENTES)
            self.responder(200, "application/json", json.dumps({"rel": rel, "left": left}).encode("utf-8"))
        elif self.path.startswith("/img/"):
            ruta = (IMG_DIR / unquote(self.path[5:])).resolve()
            if ruta.is_file() and ruta.is_relative_to(IMG_ROOT):
                mime = mimetypes.guess_type(ruta)[0] or "application/octet-stream"
                self.responder(200, mime, ruta.read_bytes())
            else:
                self.send_error(404)
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path != "/vote":
            return self.send_error(404)

        tam = int(self.headers.get("Content-Length", 0))
        datos = json.loads(self.rfile.read(tam))
        val = datos.get("val")
        if val not in ("si", "no"):
            return self.send_error(400, "Valor inválido")

        guardar_voto(datos.get("rel", ""), val)
        self.send_response(200)
        self.end_headers()


def main() -> None:
    PENDIENTES[:] = cargar_pendientes()
    print(f"Pendientes: {len(PENDIENTES)} | CSV: {CSV_PATH}\nAbre: http://127.0.0.1:8765")
    HTTPServer(("127.0.0.1", 8765), EtiquetadorHandler).serve_forever()


if __name__ == "__main__":
    main()
