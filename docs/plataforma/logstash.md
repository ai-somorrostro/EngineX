# Pipelines de Logstash

`config/elk/logstash/pipelines.yml` declara los tres pipelines del perfil de plataforma. En el entorno local activo,
`pipelines-local.yml` carga `enginex-documents` y `enginex-scraping-logs`. Ambos
entornos usan la misma entrada y el mismo filtro Grok de scraping. Cada
uno tiene su propio directorio para que Logstash no cargue el mismo `.conf` dos
veces.

| Pipeline | Directorio | Entrada | Salida |
| --- | --- | --- | --- |
| `enginex-documentos` | `pipelines/enginex-documentos/` | Kafka `enginex.documents` + HTTP `:8080` | `enginex-documents` |
| `enginex-scraping-logs` | `pipelines/enginex-scraping-logs/` | `data/logs/scraper/*.log` | `enginex-scraping-logs-YYYY.MM.dd` o `enginex-scraping-errores-YYYY.MM.dd` |
| `enginex-carga-inicial` | `pipelines/enginex-carga-inicial/` | `data/csv/mazda-catalogo.csv` | `enginex-catalogo` |

## `enginex-documentos`

- **Kafka**: topic `enginex.documents`, grupo `enginex-logstash`, JSON. El
  productor está en `rag/kafka_producer.py`. El topic se lee de
  `KAFKA_TOPIC_DOCUMENTOS`.
- **HTTP**: `POST http://127.0.0.1:8080` con cuerpo JSON. Es la vía de los
  chunks que no pasan por Kafka.
- **Salida**: `enginex-documents`, `document_id = id`. La plantilla
  `enginex-documents` es `dynamic:false`, así que los campos ECS del input HTTP
  no rompen el mapping.
- Autenticación en plataforma: `LOGSTASH_API_KEY` y TLS con la CA. El local actual usa HTTP.

Prueba manual:

```sh
curl -s -X POST http://127.0.0.1:8080 \
  -H 'Content-Type: application/json' \
  -d '{"id":"prueba-logstash","title":"Prueba","content":"texto","make":"MAZDA","model":"CX-5"}'

curl -s "http://127.0.0.1:9200/enginex-documents/_doc/prueba-logstash?pretty"
```

## `enginex-scraping-logs`

Admite dos formatos. El acordado con Oier:

```text
2026-12-10T10:32:01+01:00 INFO scrapermazda anio=2025 filas=42 errores=0 duracion=12.3s mensaje="Año 2025 listo"
```

Y el que escribe hoy `data/logs/scraper/scrapermazda.log`:

```text
2026-12-11T10:02:33,123Z INFO [mazda] 2025 mazda-cx-5: pdf=ok img=ok status=200 duration_ms=1532
```

El `grok` extrae `nivel`, `scraper`, `anio`, `filas`, `errores`,
`duracion_s`, `modelo`, `pdf`, `img`, `http_status`, `duration_ms` y el
`mensaje` opcional. La fecha se normaliza a `@timestamp`: las líneas con `Z` se
interpretan en UTC y las que no traen zona, en `Europe/Madrid`.

Las líneas malformadas o con una fecha inválida llevan la etiqueta
`_grokparsefailure_scraper` o `_dateparsefailure` y se envían a `enginex-scraping-errores-*` con
`mensaje` y `linea`, en lugar de perderse.

Los logs se leen desde `data/logs/scraper`, montado en el contenedor como
`/var/log/enginex/scraper`. El `sincedb` vive en el volumen `logstash_data`.
Hay un fichero de muestra con líneas válidas, incompletas y malformadas en
`config/elk/logstash/pruebas/scraper.log`.

## `enginex-carga-inicial`

Carga inicial del catálogo desde `data/csv/mazda-catalogo.csv`:

- El `file` input usa `mode => "read"`, `file_completed_action => "log"` y
  `sincedb_path` en el volumen.
- El filtro `csv` usa las 16 columnas exactas del fichero y descarta la
  cabecera comparando `make == "make"`.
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

En el local, la API lista `enginex-documents` y `enginex-scraping-logs`. La carga
inicial del CSV se declara en plataforma. Véanse la [prueba de reinicio](evidencias/bda-seguimiento/ingesta-y-ciclo-de-vida.txt)
y los [eventos de Mazda](evidencias/bda-seguimiento/scraping-real.txt).

## Comprobación de sintaxis

Con una CA de prueba y una clave ficticia:

```sh
for pipeline in enginex-documentos enginex-scraping-logs enginex-carga-inicial; do
  docker run --rm \
    -e LOGSTASH_API_KEY=x:y \
    -e KAFKA_BOOTSTRAP_SERVERS=kafka:29092 \
    -v "$PWD/config/elk/logstash/pipelines/$pipeline:/usr/share/logstash/pipeline:ro" \
    -v "$PWD/data/csv:/usr/share/logstash/catalogo:ro" \
    -v "$PWD/certs:/usr/share/logstash/config/certs:ro" \
    docker.elastic.co/logstash/logstash:9.5.5 \
    bin/logstash --config.test_and_exit -f /usr/share/logstash/pipeline
done
```

Debe terminar con `Configuration OK` en los tres casos.
