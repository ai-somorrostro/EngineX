#!/usr/bin/env python3
import csv, json, mimetypes, random
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import unquote

IMG_DIR = Path("/home/g6/EngineX/modelos_decision/benchmark/data/images")
CSV_PATH = Path("/home/g6/EngineX/modelos_decision/benchmark/data/etiquetas.csv")
EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}

done = set()
if CSV_PATH.exists() and CSV_PATH.stat().st_size > 0:
    with CSV_PATH.open(newline="", encoding="utf-8") as f:
        done = {Path(*r[2:], r[0]).as_posix() for r in csv.reader(f) if r and r[0] != "imagen"}
else:
    CSV_PATH.write_text("imagen,importante,marca,modelo\n", encoding="utf-8")

imgs = [p for p in IMG_DIR.rglob("*") if p.suffix.lower() in EXTS and p.relative_to(IMG_DIR).as_posix() not in done]
random.shuffle(imgs)

HTML = """<!doctype html><meta charset=utf-8><body style="margin:0;background:#111;color:#eee;font-family:sans-serif;display:flex;flex-direction:column;height:100vh;align-items:center;justify-content:center">
<div id=info style="margin:8px"></div>
<img id=img style="width:90vw;height:80vh;object-fit:contain">
<div style="margin:10px">Pulsa <b>S</b> (sí) | <b>N</b> (no)</div>
<script>
let cur=null;
async function next(){
  const r=await fetch('/next').then(r=>r.json());
  cur=r.rel;
  info.textContent=cur?`${cur} (quedan ${r.left})`:'¡Terminado!';
  img.src=cur?'/img/'+encodeURIComponent(cur):'';
}
addEventListener('keydown',async e=>{
  if(!cur)return;
  const k=e.key.toLowerCase();
  if(k!=='s'&&k!=='n')return;
  await fetch('/vote',{method:'POST',body:JSON.stringify({rel:cur,val:k==='s'?'si':'no'})});
  next();
});
next();
</script>"""

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path == "/":
            self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers()
            self.wfile.write(HTML.encode())
        elif self.path == "/next":
            rel = imgs[0].relative_to(IMG_DIR).as_posix() if imgs else None
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
            self.wfile.write(json.dumps({"rel": rel, "left": len(imgs)}).encode())
        elif self.path.startswith("/img/"):
            p = (IMG_DIR / unquote(self.path[5:])).resolve()
            if p.is_file() and str(p).startswith(str(IMG_DIR.resolve())):
                self.send_response(200); self.send_header("Content-Type", mimetypes.guess_type(p)[0] or "application/octet-stream"); self.end_headers()
                self.wfile.write(p.read_bytes())
            else:
                self.send_error(404)
    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if imgs and imgs[0].relative_to(IMG_DIR).as_posix() == data["rel"]:
            rel = imgs.pop(0).relative_to(IMG_DIR)
            with CSV_PATH.open("a", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow([rel.name, data["val"], *rel.parent.parts])
        self.send_response(200); self.end_headers()

print(f"Pendientes: {len(imgs)} | CSV: {CSV_PATH}\nAbre: http://127.0.0.1:8765")
HTTPServer(("127.0.0.1", 8765), H).serve_forever()
