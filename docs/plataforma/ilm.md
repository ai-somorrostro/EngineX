# ILM, rollover y retención

Las políticas viven en `config/elk/elasticsearch/ilm/` y se cargan con:

```sh
bash scripts/plataforma/cargar_ilm.sh
```

`scripts/plataforma/cargar_plantillas.sh` también las carga, porque recorre la
carpeta `ilm/` antes de las plantillas.

## `enginex-historial-policy` · historial de preguntas

| Fase | Edad | Acciones |
| --- | --- | --- |
| hot | `0ms` | `rollover` a los **7 días** o al llegar a **1 GB** por shard primario; prioridad 100 |
| warm | `7d` | prioridad 50 |
| delete | `90d` | borrado |

El historial de preguntas **solo añade documentos**: `rag/api.py` usa
`POST /enginex-historial/_doc` sin `_id`, así que el rollover no rompe nada. El
alias de escritura es `enginex-historial` y el índice inicial es
`enginex-historial-000001`.

`enginex-historial` era un índice con el mapping dinámico. La migración a alias
se hace una sola vez con:

```sh
bash scripts/plataforma/migrar_historial_alias.sh
```

El script:

1. Comprueba que la plantilla y la política están cargadas.
2. Crea `enginex-historial-000001` con la plantilla nueva.
3. Reindexa el índice antiguo y compara los conteos.
4. Solo si coinciden, en una única petición `_aliases` elimina el índice
   antiguo y crea el alias `enginex-historial` con `is_write_index: true`.

Si algo falla antes del paso 4, el índice antiguo no se toca. Si el alias ya
apunta a `enginex-historial-000001`, el script no hace nada.

> **Pausa obligatoria antes de ejecutarlo:** avisar a Mikel y parar la API. La
> migración está pensada para ejecutarse una vez, con el historial sin
> escrituras.

## `enginex-scraping-logs-policy` · logs del scraper

| Fase | Edad | Acciones |
| --- | --- | --- |
| hot | `0ms` | prioridad 100 |
| warm | `7d` | prioridad 50 y `shrink` a 1 shard |
| delete | `30d` | borrado |

**No lleva rollover** porque el índice ya es diario
(`enginex-scraping-logs-YYYY.MM.dd`). El rollover añadiría una segunda capa de
rotación innecesaria. La retención de 30 días se justifica porque son logs
operativos, no datos de negocio.

## Historial de conversaciones: sin rollover

`enginex-historial-chats` **no** lleva política con rollover porque
`rag/conversaciones.py` actualiza el mismo documento por `_id` y usa
`revision` para controlar escrituras concurrentes. Si el índice rotara, la
actualización podría escribir en un índice nuevo y dejar el documento antiguo
en el anterior.

Propuesta de retención (no implementada en esta rama porque toca código de
Mikel): un `_delete_by_query` programado sobre `fecha < now-90d`. Se puede
lanzar desde una tarea de Prefect o un cron:

```sh
curl --cacert certs/ca.crt -u elastic \
  -X POST "https://127.0.0.1:9200/enginex-historial-chats/_delete_by_query?conflicts=proceed" \
  -H 'Content-Type: application/json' \
  -d '{"query":{"range":{"fecha":{"lt":"now-90d"}}}}'
```

La retención de 90 días del historial de preguntas es la propuesta para el
análisis de riesgos (RGPD) de Mikel: se conserva lo necesario para métricas de
uso y se borra lo antiguo.

## Prueba con tiempos cortos

`scripts/plataforma/probar_ilm.sh` crea una política de prueba
(`enginex-ilmtest-policy`) con rollover a 1 minuto o 1 documento, un índice
`enginex-ilmtest-000001` con alias de escritura y espera a que ILM cree
`enginex-ilmtest-000002`. Baja `indices.lifecycle.poll_interval` a `1m`, guarda
la salida de `_ilm/explain` y al terminar restaura el intervalo y borra los
índices y la política de prueba.

La última ejecución está en
`docs/plataforma/evidencias/44/prueba-ilm.txt`. Se completó en el intento 7
(unos 70 segundos) y el alias pasó a `enginex-ilmtest-000002`.

## Comprobación manual

```sh
curl --cacert certs/ca.crt -u elastic "https://127.0.0.1:9200/_ilm/policy?pretty"
curl --cacert certs/ca.crt -u elastic "https://127.0.0.1:9200/enginex-historial/_ilm/explain?pretty"
curl --cacert certs/ca.crt -u elastic "https://127.0.0.1:9200/_cat/aliases/enginex-historial?v"
```

`_ilm/explain` debe mostrar `managed: true`, la fase `hot` y, cuando toque, la
acción `rollover`. `_cat/aliases` debe mostrar `is_write_index: true` en el
índice actual.

## Errores de scraping

La plantilla `enginex-scraping-errores` aplica `enginex-scraping-errores-policy` a los índices diarios nuevos. La política elimina los índices a los 30 días. Los registros de comprobación están en [la evidencia de ingesta e ILM](evidencias/bda-seguimiento/ingesta-y-ciclo-de-vida.txt).
