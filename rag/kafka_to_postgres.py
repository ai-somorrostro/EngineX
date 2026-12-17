import json
import logging
import os
from hashlib import sha256
from pathlib import Path

import polars as pl
import psycopg
from confluent_kafka import Consumer, TopicPartition
from prefect import flow, get_run_logger, task
from prefect.exceptions import MissingContextError

KAFKA_URL = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
KAFKA_TOPIC = os.getenv("KAFKA_TOPIC", "rag-chunks")
POSTGRES_URL = os.getenv("POSTGRES_DSN", "postgresql://postgres:postgres@localhost:5432/postgres")
SCHEMA_SQL = Path(__file__).resolve().parent / "sql" / "schema.sql"


def separar_eventos(lote):
    """Conserva el contenido válido y registra solo metadatos de los rechazos."""
    validos, rechazados = [], []
    for mensaje in lote:
        if mensaje is None:
            continue
        if mensaje.error():
            raise RuntimeError(f"Error al consumir Kafka: {mensaje.error()}")
        valor = mensaje.value()
        try:
            if valor is None:
                raise ValueError("mensaje vacío")
            evento = json.loads(valor)
            if not isinstance(evento, dict):
                raise ValueError("el JSON no es un objeto")
            if any(not isinstance(evento.get(k), str) or not evento[k].strip()
                   for k in ("id", "document_id", "title", "source")):
                raise ValueError("faltan identificadores, título o fuente")
            if not isinstance(evento.get("content"), str):
                raise ValueError("contenido inválido")
            evento.setdefault("subcarpeta", None)
            for k in ("page", "row"):
                dato = evento.get(k)
                if dato is not None and (type(dato) is not int or not 1 <= dato <= 2147483647):
                    raise ValueError("página o fila inválida")
            if evento["subcarpeta"] is not None and not isinstance(evento["subcarpeta"], str):
                raise ValueError("marca inválida")
            if evento.get("image_id") is not None and (
                not evento.get("page") or not all(
                    isinstance(evento.get(k), str) and evento[k].strip()
                    for k in ("image_id", "image_path")
                )
            ):
                raise ValueError("imagen sin página o referencia válida")
            claves = ("id", "document_id", "title", "source", "content", "subcarpeta",
                      "page", "row", "image_id", "image_path")
            validos.append({k: evento.get(k) for k in claves})
        except (ValueError, UnicodeError, RecursionError) as error:
            motivo = ("JSON no válido" if isinstance(error, (json.JSONDecodeError, UnicodeError, RecursionError))
                      else str(error))
            rechazados.append((
                mensaje.topic(), mensaje.partition(), mensaje.offset(), motivo,
                sha256(valor or b"").hexdigest(),
            ))
    return validos, rechazados


def confirmar_lote(consumer, lote):
    """Confirma el siguiente offset de cada partición tras la transacción SQL."""
    offsets = {}
    for mensaje in lote:
        if mensaje is not None:
            clave = (mensaje.topic(), mensaje.partition())
            offsets[clave] = max(offsets.get(clave, 0), mensaje.offset() + 1)
    if offsets:
        confirmados = consumer.commit(
            offsets=[TopicPartition(topic, particion, offset)
                     for (topic, particion), offset in offsets.items()],
            asynchronous=False,
        )
        if not confirmados or len(confirmados) != len(offsets) or any(t.error for t in confirmados):
            raise RuntimeError("Kafka no confirmó todos los offsets del lote")


@task(retries=1, retry_delay_seconds=2)
def limpiar_datos(mensajes: list[dict]) -> tuple[list[tuple], list[tuple], list[tuple]]:
    """Limpia los chunks recibidos de Kafka usando Polars y valida calidad e integridad."""
    if not mensajes:
        return [], [], []
    df = pl.DataFrame(mensajes, infer_schema_length=None)

    # Extraer año del título si empieza por 4 dígitos (ej. "2022_cx-3") y validar rango automotriz
    anio_extraido = pl.col("title").str.extract(r"^(\d{4})[-_]", 1)
    anio_num = anio_extraido.cast(pl.Int64, strict=False)
    df = df.with_columns(
        pl.col("content").str.replace_all(r"\s+", " ").str.strip_chars(),
        anio_extraido.alias("_anio_raw"),
        pl.when(anio_num.is_between(1886, 2100))
        .then(anio_num)
        .otherwise(None)
        .alias("anio"),
        pl.col("subcarpeta").cast(pl.String).str.strip_chars()
        .replace("", None).fill_null("sin-marca").str.to_lowercase().alias("marca"),
    )

    # 1) Tabla documentos (uno por cada manual/csv; metadatos de documento son homogéneos)
    docs_raw = df.select(["document_id", "title", "source", "marca", "anio", "_anio_raw"])
    docs_dedup = docs_raw.unique("document_id", keep="first", maintain_order=True)
    anios_invalidos = docs_dedup.filter(
        pl.col("_anio_raw").is_not_null() & pl.col("anio").is_null()
    ).height
    docs = docs_dedup.drop("_anio_raw")

    # 2) Tabla fragmentos (solo texto, sin imágenes)
    es_texto = pl.col("image_id").is_null() if "image_id" in df.columns else pl.lit(True)
    frags_raw = df.filter(es_texto).select([
        "id",
        "document_id",
        pl.col("page") if "page" in df.columns else pl.lit(None).alias("page"),
        pl.col("row") if "row" in df.columns else pl.lit(None).alias("row"),
        "content",
    ])
    frags = frags_raw.unique("id", keep="first", maintain_order=True)

    # 3) Tabla imagenes (solo si el lote trae imágenes)
    if "image_id" in df.columns:
        imgs_raw = df.filter(pl.col("image_id").is_not_null()).select(
            ["id", "document_id", "page", "image_id", "image_path"]
        )
        imgs = imgs_raw.unique("id", keep="first", maintain_order=True)
    else:
        imgs_raw = pl.DataFrame()
        imgs = pl.DataFrame()

    # Validación de integridad referencial antes de persistir en PostgreSQL
    huerfanos_frag = frags.join(docs, on="document_id", how="anti").height
    huerfanos_img = imgs.join(docs, on="document_id", how="anti").height if imgs.height else 0
    if huerfanos_frag or huerfanos_img:
        raise ValueError(
            f"Integridad referencial rota: fragmentos huérfanos={huerfanos_frag}, imágenes huérfanas={huerfanos_img}"
        )

    try:
        logger = get_run_logger()
    except MissingContextError:
        logger = logging.getLogger(__name__)
    logger.info(
        "Calidad Polars: mensajes=%d | docs=%d (sin_anio=%d, anio_fuera_rango=%d, sin_marca=%d) | "
        "frags=%d (dups=%d) | imgs=%d (dups=%d) | huerfanos=0",
        df.height,
        docs.height,
        docs["anio"].null_count(),
        anios_invalidos,
        docs.filter(pl.col("marca") == "sin-marca").height,
        frags.height,
        frags_raw.height - frags.height,
        imgs.height,
        imgs_raw.height - imgs.height,
    )
    return docs.rows(), frags.rows(), imgs.rows()


def fallo_transitorio(state):
    try:
        state.result()
    except (psycopg.OperationalError, psycopg.errors.SerializationFailure, psycopg.errors.DeadlockDetected):
        return True
    except Exception:
        return False
    return False


@task(retries=2, retry_delay_seconds=3, retry_condition_fn=lambda task, task_run, state: fallo_transitorio(state))
def guardar_en_postgres(docs: list[tuple], frags: list[tuple], imgs: list[tuple], rechazados=()) -> None:
    """Guarda documentos, fragmentos e imágenes en PostgreSQL."""
    with psycopg.connect(POSTGRES_URL) as conn:
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO documentos (document_id, titulo, fuente, marca, anio) "
                "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (document_id) DO NOTHING",
                docs,
            )
            cur.executemany(
                "INSERT INTO fragmentos (chunk_id, document_id, pagina, fila, contenido) "
                "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (chunk_id) DO NOTHING",
                frags,
            )
            if imgs:
                cur.executemany(
                    "INSERT INTO imagenes (chunk_id, document_id, pagina, image_id, image_path) "
                    "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (chunk_id) DO NOTHING",
                    imgs,
                )

            if rechazados:
                cur.executemany(
                    "INSERT INTO ingesta_rechazos (topic, particion, kafka_offset, motivo, huella) "
                    "VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                    rechazados,
                )


@flow(name="rag-kafka-to-postgres")
def kafka_to_postgres() -> None:
    """Lee mensajes de Kafka, los limpia con Polars y los guarda en PostgreSQL."""
    # Crear las tablas si todavía no existen
    with psycopg.connect(POSTGRES_URL) as conn:
        conn.execute(SCHEMA_SQL.read_text(encoding="utf-8"))

    # Conectarse a Kafka
    consumer = Consumer({
        "bootstrap.servers": KAFKA_URL,
        "group.id": os.getenv("KAFKA_GROUP_ID", "enginex-postgres"),
        "enable.auto.commit": False,
        "enable.auto.offset.store": False,
        "auto.offset.reset": "earliest",
    })
    consumer.subscribe([KAFKA_TOPIC])
    print(f"Escuchando '{KAFKA_TOPIC}' en {KAFKA_URL} -> PostgreSQL")

    try:
        while True:
            # Leer hasta 500 mensajes de golpe (espera máximo 2 segundos)
            lote = consumer.consume(num_messages=500, timeout=2.0)
            if not lote:
                continue
            mensajes, rechazados = separar_eventos(lote)
            docs, frags, imgs = limpiar_datos(mensajes)
            guardar_en_postgres(docs, frags, imgs, rechazados)
            confirmar_lote(consumer, lote)
            print(f"Guardados: {len(docs)} docs, {len(frags)} fragmentos, {len(imgs)} imágenes; "
                  f"rechazos: {len(rechazados)}")
    except KeyboardInterrupt:
        print("Consumidor detenido.")
    finally:
        consumer.close()


if __name__ == "__main__":
    kafka_to_postgres()
