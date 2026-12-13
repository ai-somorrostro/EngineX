# Pipelines de Logstash

`config/elk/logstash/pipelines.yml` declara tres pipelines independientes. Cada
uno tiene su propio directorio para que Logstash no cargue el mismo `.conf` dos
veces.

| Pipeline | Directorio | Entrada | Salida |
| --- | --- | --- | --- |
| `enginex-documents` | `pipeline/documents/` | Kafka `enginex.documents` + HTTP `:8080` | `enginex-documents` |
| `enginex-scraping-logs` | `pipeline/scraping-logs/` | `data/logs/scraper/*.log` | `enginex-scraping-logs-YYYY.MM.dd` o `enginex-scraping-errores-YYYY.MM.dd` |
| `enginex-catalogo` | `pipeline/catalogo/` | `data/csv/mazda-catalogo.csv` | `enginex-catalogo` |

## `enginex-documents`

- **Kafka**: topic `enginex.documents`, grupo `enginex-logstash`, JSON. El
  productor está en `rag/kafka_producer.py`.
- **HTTP**: `POST http://127.0.0.1:8080` con cuerpo JSON. Es la vía de los
  chunks que no pasan por Kafka.
- **Salida**: `enginex-documents`, `document_id = id`. La plantilla
  `enginex-documents` es `dynamic:false`, así que los campos ECS del input HTTP
  no rompen el mapping.
- Autenticación: `LOGSTASH_API_KEY` (rol `enginex-logstash`) y TLS con la CA del
  clúster.

Prueba manual:

```sh
curl -s -X POST http://127.0.0.1:8080 \
  -H 'Content-Type: application/json' \
  -d '{"id":"prueba-logstash","title":"Prueba","content":"texto","make":"MAZDA","model":"CX-5"}'

curl -s "http://127.0.0.1:9200/enginex-documents/_doc/prueba-logstash?pretty"
```

## `enginex-scraping-logs`

Lee el log real del scraper:

```text
2026-12-11T10:02:33,123Z INFO [mazda] 2025 mazda-cx-5: pdf=ok img=ok status=200 duration_ms=1532
```

El `grok` extrae `nivel`, `scraper`, `anio`, `modelo`, `pdf`, `img`,
`http_status`, `duration_ms` y el detalle opcional en `mensaje`. El `date`
convierte el timestamp a `@timestamp` en UTC y se calcula `duracion_s`.

Las líneas que **no** cumplen el formato llevan la etiqueta
`_grokparsefailure_scraper` y se envían a `enginex-scraping-errores-*` con
`mensaje` y `linea`, en lugar de perderse. La segunda variante del `grok`
(`timestamp NIVEL mensaje`) admite líneas informativas sueltas.

Los logs se leen desde `data/logs/scraper`, montado en el contenedor como
`/var/log/enginex/scraper`. El `sincedb` vive en el volumen `logstash_data`.

## `enginex-catalogo`

Carga inicial del catálogo desde `data/csv/mazda-catalogo.csv`:

- El CSV se parsea con la librería estándar de Ruby porque la imagen oficial de
  Logstash no trae el codec `csv`.
- Se usan las 16 columnas exactas del fichero; la cabecera se descarta.
- Los campos numéricos se convierten a entero y los vacíos se eliminan, porque
  la plantilla `enginex-catalogo` es `dynamic:strict`.
- `enginePowerBhp`, `seats`, `yearFrom` y `yearTo` son enteros.
  `engineDisplacement` es `keyword` porque el CSV trae valores como `2.5 L`.
- Un `fingerprint` sobre marca, modelo, años, código y carrocería genera un id
  estable. Volver a cargar el CSV actualiza los documentos en lugar de
  duplicarlos; `codigo_modelo` solo no basta porque hay varias filas por código.

El pipeline se ejecuta al arrancar Logstash y relee el CSV en cada reinicio. Si
el fichero no existe, el input espera; no bloquea los otros pipelines.

## Arranque

```sh
docker compose up -d logstash
docker compose logs -f logstash
curl -s http://127.0.0.1:9600/_node/pipelines?pretty
```

La API de monitorización debe listar `enginex-documents`,
`enginex-scraping-logs` y `enginex-catalogo` como `running`.

## Comprobación de sintaxis

Con una CA de prueba y una clave ficticia:

```sh
for pipeline in documents scraping-logs catalogo; do
  docker run --rm \
    -e LOGSTASH_API_KEY=x:y \
    -e KAFKA_BOOTSTRAP_SERVERS=kafka:29092 \
    -v "$PWD/config/elk/logstash/pipeline/$pipeline:/usr/share/logstash/pipeline:ro" \
    -v "$PWD/certs:/usr/share/logstash/config/certs:ro" \
    docker.elastic.co/logstash/logstash:9.5.5 \
    bin/logstash --config.test_and_exit -f /usr/share/logstash/pipeline
done
```

Debe terminar con `Configuration OK` en los tres casos.
