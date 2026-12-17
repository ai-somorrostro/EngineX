# Evidencias de Orquestación con Prefect (SBD)

Este documento recoge la configuración de reintentos, dependencias y muestras reales de ejecución registradas en el servidor **Prefect** (`http://127.0.0.1:4200`).

---

## 1. Deployments y tareas configuradas

Todos los procesos del pipeline están definidos como `@flow` y `@task` de Prefect e incorporan políticas explícitas de reintento:

| Flow / Deployment | Archivo | Task(s) | Política de reintentos |
| :--- | :--- | :--- | :--- |
| `scraper-mazda` | [rag/scrapers/scrapermazda.py](../../../rag/scrapers/scrapermazda.py) | `scrapear-anio` | `retries=2, retry_delay_seconds=10` |
| `rag-chunking/chunking-manual` | [rag/run_chunking.py](../../../rag/run_chunking.py) | `process_file` | `retries=2, retry_delay_seconds=10` |
| `rag-limpieza-imagenes/limpieza-imagenes` | [rag/limpieza_imagenes.py](../../../rag/limpieza_imagenes.py) | `limpiar_lotes_globales` | `retries=1, retry_delay_seconds=5` |
| `indexar-manuales` | [rag/indexar_manuales.py](../../../rag/indexar_manuales.py) | `indexar-manual` | `retries=2, retry_delay_seconds=5` |
| `web-actualizar-catalogo/actualizar-web` | [rag/actualizar_web.py](../../../rag/actualizar_web.py) | `importar-catalogo-web` | `retries=2, retry_delay_seconds=5` |
| `rag-kafka-to-postgres` | [rag/kafka_to_postgres.py](../../../rag/kafka_to_postgres.py) | `limpiar_datos`, `guardar_en_postgres` | `limpiar_datos`: `retries=1, retry_delay_seconds=2`<br>`guardar_en_postgres`: `retries=2, retry_delay_seconds=3` solo en errores transitorios (`OperationalError`, `SerializationFailure`, `DeadlockDetected`) |

---

## 2. Muestras reales de ejecuciones en Prefect UI / API

Consulta directa a `POST http://127.0.0.1:4200/api/flow_runs/filter`:

| Flow Run | Estado | Inicio (UTC) | Propósito |
| :--- | :--- | :--- | :--- |
| `fluffy-wallaby` (`9f086ed8-027b-474c-bdba-f2629f3b987b`) | `COMPLETED` | `2026-12-17T09:21:48Z` | Verificación E2E Kafka → Polars → PostgreSQL + fallo controlado con reintento |
| `traditional-chachalaca` | `COMPLETED` | `2026-12-11T08:22:10Z` | Ejecución del pipeline de ingesta |
| `quiet-sloth` | `COMPLETED` | `2026-12-11T08:19:15Z` | Ejecución del pipeline de ingesta |
| `petite-junglefowl` | `COMPLETED` | `2026-12-10T11:35:12Z` | Ejecución del pipeline |

---

## 3. Ejemplo de fallo controlado, reintento y recuperación

Durante la ejecución `fluffy-wallaby` (`http://127.0.0.1:4200/runs/flow-run/9f086ed8-027b-474c-bdba-f2629f3b987b`), se ejecutó la tarea `tarea-fallo-controlado` (`retries=2, retry_delay_seconds=1`) simulando un `psycopg.OperationalError` en el primer intento:

```text
09:21:48.263 | INFO    | Flow run 'fluffy-wallaby' - Beginning flow run 'fluffy-wallaby' for flow 'sbd-verificacion-e2e'
09:21:52.402 | INFO    | Task run 'limpiar_datos-b85' - Calidad Polars: mensajes=3 | docs=2 (sin_anio=1, anio_fuera_rango=1, sin_marca=1) | frags=2 (dups=1) | imgs=0 (dups=0) | huerfanos=0
09:21:52.405 | INFO    | Task run 'limpiar_datos-b85' - Finished in state Completed()
09:21:52.422 | INFO    | Task run 'guardar_en_postgres-bf8' - Finished in state Completed()
09:21:52.428 | WARNING | Task run 'tarea-fallo-controlado-9bf' - Intento 1: simulando fallo transitorio de PostgreSQL
09:21:52.429 | INFO    | Task run 'tarea-fallo-controlado-9bf' - Task run failed with exception: OperationalError('Fallo transitorio simulado en intento 1') - Retry 1/2 will start 1 second(s) from now
09:21:53.430 | INFO    | Task run 'tarea-fallo-controlado-9bf' - Intento 2: recuperación completada con éxito
09:21:53.433 | INFO    | Task run 'tarea-fallo-controlado-9bf' - Finished in state Completed()
09:21:53.462 | INFO    | Flow run 'fluffy-wallaby' - Finished in state Completed()
```

Verificación vía API (`POST http://127.0.0.1:4200/api/task_runs/filter`):

```text
tarea-fallo-controlado-9bf | state: COMPLETED | run_count: 2 | id: 01a2834e-d92b-78a7-ae63-6d4a23968c01
guardar_en_postgres-bf8    | state: COMPLETED | run_count: 1 | id: 01a2834e-d916-793a-822c-1c98e17b8cc3
limpiar_datos-b85          | state: COMPLETED | run_count: 1 | id: 01a2834e-d903-7d0b-b36e-e9ff93a7acd4
```

Esto demuestra que Prefect registra cada intento (`run_count: 2`), espera `retry_delay_seconds`, reintenta automáticamente y marca el flujo como `COMPLETED` tras la recuperación.
