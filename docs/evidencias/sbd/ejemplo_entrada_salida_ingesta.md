# Ejemplos reales de entrada, salida y detección de fallos (PIA · Recogida de datos)

Este documento reúne ejemplos reales del sistema de recogida de datos de **EngineX** ([rag/scrapers/scrapermazda.py](../../../rag/scrapers/scrapermazda.py), [rag/watch_docs.py](../../../rag/watch_docs.py), [rag/loader.py](../../../rag/loader.py) y [rag/run_chunking.py](../../../rag/run_chunking.py)).

---

## 1. Ejemplo de entrada y salida · Scraper Mazda USA

### Entrada (fuentes remotas de Mazda USA)

1. **Listado de modelos por año** (`GET https://www.mazdausa.com/api/vehicles/2026/all`):
   Devuelve JSON en `body[]` con `code` (p. ej. `26C30`), `title` (`MAZDA CX-30`) e `isEvModel` (`false`).
2. **Página de manuales** (`GET https://www.mazdausa.com/owners/how-to-use-my-mazda?year=2026&mc=26C30`):
   HTML con enlaces `<a href="...pdf">` filtrados por `"owner's manual"` / `"owners manual"` excluyendo `"mazda connect"`.
3. **Ficha técnica embebida** (`GET https://www.mazdausa.com/vehicles/cx-30`):
   Bloque JSON-LD `seoSchemaFromAem` (`@type: Car/Vehicle`) con `bodyType`, `vehicleConfiguration`, `vehicleEngine` (`enginePower`, `engineDisplacement`), `fuelType`, `vehicleTransmission`, `driveWheelConfiguration` y `seatingCapacity`.
4. **Foto principal** (`GET https://news.mazdausa.com/index.php?s=search_results&query=2026+cx-30`):
   Primera imagen del vehículo válida (descartando logos corporativos).

### Salida generada en el repositorio

- **Manual PDF descargado:** `data/docs/mazda/2026-cx-30-owners-manual.pdf`
- **Foto principal PNG:** `data/images/mazda/cx-30/1_cx-30_principal_001.png`
- **Fila en `data/csv/mazda-catalogo.csv`** (escritura atómica `.csv.part` → `mazda-catalogo.csv`):

```csv
make,model,yearFrom,yearTo,codigo_modelo,es_ev,bodyType,categoria,enginePowerBhp,engineFuelType,gearboxType,drivetrain,seats,engineDisplacement,ruta_pdf,ruta_imagenes
MAZDA,MAZDA CX-5,2027,2027,27CX5,false,SUV,Crossover SUV,187,Gasoline,6-speed automatic transmission,AllWheelDriveConfiguration,5,2.5 L,data/docs/mazda/2026-cx-5-owners-manual.pdf,data/images/mazda/cx-5
```

- **Línea de registro estructurado** en `data/logs/scraper/scrapermazda.log` (consumida por Logstash con `grok`):

```text
2026-12-10T09:15:12,341Z INFO [mazda] 2026 mazda-cx-30: pdf=OK img=OK status=200 duration_ms=1842
```

---

## 2. Ejemplo de entrada y salida · Extracción y chunking a Markdown

### Entrada

- PDF oficial en carpeta vigilada: `data/docs/mazda/2022_cx-3_manual_en_optimized.pdf` (página 444, que contiene texto con saltos de línea, símbolos de lista y una ilustración de cambio de rueda).

### Salida (`data/markdown/mazda/2022_cx-3_manual_en_optimized.md`)

Cada página genera fragmentos de texto (máx. 800 caracteres, 100 de solape) y referencias a imágenes deduplicadas por SHA-256:

```markdown
## Chunk 733

<!-- {"id": "docs/mazda/2022_cx-3_manual_en_optimized.pdf#p444-1", "document_id": "docs/mazda/2022_cx-3_manual_en_optimized.pdf", "title": "2022_cx-3_manual_en_optimized", "source": "manual_pdf", "page": 444} -->

Damage could occur during installation if the wheel cover is not properly aligned. 2. Loosen the lug nuts by turning them counterclockwise one turn each, but do not remove any lug nuts until the tire has been raised off the ground. ...

---

## Chunk 735

<!-- {"id": "docs/mazda/2022_cx-3_manual_en_optimized.pdf#p444-img-873423729e351ef77ab59c9c8c536835cb03766bb76efee980a835f8a224d892-1", "document_id": "docs/mazda/2022_cx-3_manual_en_optimized.pdf", "title": "2022_cx-3_manual_en_optimized", "source": "manual_pdf", "page": 444, "image_id": "873423729e351ef77ab59c9c8c536835cb03766bb76efee980a835f8a224d892", "image_path": "../../images/mazda/cx-3/imagen-873423729e351ef77ab5.png"} -->

![Imagen de la página 444](../../images/mazda/cx-3/imagen-873423729e351ef77ab5.png)
```

---

## 3. Cómo saber si una fuente ha fallado

1. **Log del scraper (`data/logs/scraper/scrapermazda.log`):**
   - Si falla una petición HTTP (`requests.RequestException`), `scrapermazda.py` escribe `ERROR`, `pdf=ERR` y el código HTTP (`status=404`, `500`, etc.) junto con el detalle del error:
     ```text
     2026-12-10T09:16:04,118Z ERROR [mazda] 2026 mazda-mx-30: pdf=ERR img=SKIP status=404 duration_ms=520 404 Client Error: Not Found
     ```
   - Si falla solo la foto de `news.mazdausa.com`, registra `img=ERR` o un `WARNING` en Prefect sin detener la descarga del PDF ni el CSV.
   - Si falla `/api/vehicles/{anio}/all`, el año completo queda registrado como `WARNING Año {anio} omitido`.
   - En Logstash (`020-filter-grok.conf`), estas líneas se indexan en `enginex-scraping-logs-YYYY.MM.dd` con `log_level: ERROR` y `http_status` para consultarlas en Kibana.
2. **Logs de los procesos automáticos (`/tmp/*.log`) y Prefect UI (`http://127.0.0.1:4200`):**
   - `watch_docs` escribe `[ERROR] No se pudo leer ...` o `[ERROR] No se pudo lanzar ...` en `/tmp/watch_docs.log`.
   - `chunking-manual` reintenta cada archivo hasta 2 veces (`retries=2, retry_delay_seconds=10`) y marca el *Flow Run* en estado `Failed` si un PDF no tiene texto ni imágenes o falla tras los reintentos.
