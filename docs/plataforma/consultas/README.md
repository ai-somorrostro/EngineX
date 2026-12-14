# Consultas de Elasticsearch

Cada consulta responde a una pregunta concreta del proyecto. Los ficheros JSON
tienen dos claves: `index` y `body`. Se ejecutan con:

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r scripts/plataforma/requirements.txt

# Todas
python scripts/plataforma/consultas.py

# Una sola
python scripts/plataforma/consultas.py 02-manuales
```

El script lee `.env` (o el entorno) y usa `ES_URL`, `ES_CA_CERT`,
`ELASTIC_API_KEY` y, si no hay API key, `ELASTIC_PASSWORD`. Con seguridad
activada hay que usar `https://127.0.0.1:9200` y `certs/ca.crt`.

Los resultados que aparecen abajo son de la ejecución real del 13/12/2026
sobre el clúster local, no ejemplos inventados.

## 01 · Vehículos de gasolina con potencia entre 150 y 250 CV

**Pregunta:** ¿qué coches de gasolina tienen una potencia razonable, sin contar
los eléctricos?

```sh
python scripts/plataforma/consultas.py 01
```

`bool` con dos `filter` (`term` de combustible y `range` de potencia) y un
`must_not` para los eléctricos. Se usa `filter` porque no hace falta puntuación:
solo interesa que se cumplan las condiciones.

**Resultado real:** 41 documentos. Los primeros, ordenados por potencia, son
Mazda CX-5 2027, 2026, 2025 y CX-50 2026, todos con 187 CV y carrocería SUV.
El catálogo local tiene 311 documentos únicos cargados desde el CSV.

## 02 · Búsqueda en manuales tolerante a erratas

**Pregunta:** si el usuario escribe `tyre presure` en vez de
`tyre pressure`, ¿encuentra el manual?

```sh
python scripts/plataforma/consultas.py 02
```

`match` sobre `text` con `fuzziness: auto` y `highlight`. El analizador inglés
del índice convierte `tyres`/`tires` y aplica stemming.

**Resultado real:** más de 10.000 fragmentos (el índice tiene 261.630). Los
primeros son Audi Q4 e-tron 2026, página 271, y Audi Q6 e-tron 2026, página 304,
con resaltados como
`The <em>tyre</em> <em>pressures</em> should only be checked when the tyres are cold.`

## 03 · Frase aproximada en manuales

**Pregunta:** ¿aparece la frase `tire pressure monitoring` aunque haya palabras
en medio?

```sh
python scripts/plataforma/consultas.py 03
```

`match_phrase` con `slop: 3`: permite hasta tres palabras entre los términos.

**Resultado real:** 3.495 fragmentos. Los primeros son Mazda MX-5 2016, página
106, y Mazda CX-50 2026, página 146, con el título
`Tire Pressure Monitoring System (TPMS)`.

## 04 · Búsqueda priorizada por marca y modelo

**Pregunta:** para `engine oil`, ¿puedo hacer que los manuales de Mazda CX-5
aparezcan antes que el resto?

```sh
python scripts/plataforma/consultas.py 04
```

`bool` con `must` (texto) y dos `should` con `boost` (Mazda ×3, CX-5 ×2),
`minimum_should_match: 1`.

**Resultado real:** los dos primeros son Mazda CX-5 2016 (página 531, score
15,70) y 2013 (página 411, score 15,65). Sin el `boost`, el orden dependería solo
de la relevancia del texto.

## 05 · Ejecuciones del scraper por día

**Pregunta:** ¿cuántas líneas de scraping hay cada día, cuántas filas y errores,
y cuánto dura?

```sh
python scripts/plataforma/consultas.py 05
```

`date_histogram` diario sobre `@timestamp`, con subagregaciones `terms` por año
scrapeado, `avg` de filas y duración, y `sum` de errores.

**Resultado real:** 3 documentos de muestra en `enginex-scraping-logs-*`:
2026-12-10 (1 línea, 42 filas, 0 errores, 12,3 s) y 2026-12-11 (2 líneas, sin
`filas`, 0 errores, 0,89 s de media). Son las líneas de
`config/elk/logstash/pruebas/scraper.log`; con los logs reales el histograma se
llena solo.

## 06 · Uso del chatbot por día, marca y estado

**Pregunta:** ¿cuántas preguntas recibe el asistente, de qué marcas y con qué
tiempos de respuesta?

```sh
python scripts/plataforma/consultas.py 06
```

`date_histogram` sobre `fecha` y subagregaciones `terms` de `marca`, `modelo` y
`estado`, más `percentiles` de `tiempo_respuesta_ms` (50 y 95).

**Resultado real:** 3 documentos en el historial de los últimos 30 días:
2026-12-11 con 2 consultas de Mazda CX-30, estado `respondida`, percentil 50 y 95
de 3.974 ms; 2026-12-13 con 1 consulta, 28.936 ms. La muestra es pequeña porque
el historial solo tiene 7 documentos.

## 07 · Catálogo por carrocería con estadísticas de potencia

**Pregunta:** ¿cómo se distribuye la potencia por tipo de carrocería?

```sh
python scripts/plataforma/consultas.py 07
```

`terms` sobre `bodyType` (excluyendo el valor vacío) con `stats` de
`enginePowerBhp` y `terms` de marca.

**Resultado real:** 48 vehículos con carrocería informada. SUV: 38 vehículos,
potencia mínima 68 CV, máxima 280 CV, media 180,74 CV. Sedán: 10 vehículos,
todos 186 CV. El resto del CSV no trae `bodyType`.

## 08 · Listado paginado con `search_after`

**Pregunta:** ¿cómo recorro los manuales sin saltarme ni repetir documentos?

```sh
python scripts/plataforma/consultas.py 08
```

`_source` filtrado, `sort` por marca, modelo, año, página y `document_page`, y
`_doc` como desempate. El script ejecuta la primera página, toma el `sort` del
último resultado y lanza la segunda con `search_after`. `_doc` es estable porque
`enginex-manuales` tiene un solo shard; si se reindexa con más shards habría que
usar un `point-in-time` y `_shard_doc`.

**Resultado real:** primera página: Audi A3 2026, páginas 1, 2 y 3. Segunda
página: siguientes fragmentos desde la página 3 y la página 4. No se repite el
mismo documento, aunque una misma página tenga varios fragmentos.

## Notas

- Las consultas 02–04 y 08 usan `enginex-manuales` (261.630 fragmentos).
- Las consultas 01 y 07 usan `enginex-catalogo` (311 documentos únicos).
- La consulta 05 usa `enginex-scraping-logs-*`; ahora mismo contiene las líneas
  de muestra, no una ejecución completa del scraper.
- La consulta 06 usa el alias `enginex-historial`, que ya apunta a
  `enginex-historial-000001`.
