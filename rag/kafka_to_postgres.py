import json
import os
from pathlib import Path

import polars as pl
import psycopg
from confluent_kafka import Consumer
from prefect import flow, task

KAFKA_URL = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
KAFKA_TOPIC = os.getenv("KAFKA_TOPIC", "rag-chunks")
POSTGRES_URL = os.getenv("POSTGRES_DSN", "postgresql://postgres:postgres@localhost:5432/postgres")
SCHEMA_SQL = Path(__file__).resolve().parent / "sql" / "schema.sql"


@task
def limpiar_datos(mensajes: list[dict]) -> tuple[list[tuple], list[tuple], list[tuple]]:
    """Limpia los chunks recibidos de Kafka usando Polars."""
    df = pl.DataFrame(mensajes)

    # Extraer año del título si empieza por 4 dígitos (ej. "2022_cx-3")
    df = df.with_columns(
        pl.col("content").str.replace_all(r"\s+", " ").str.strip_chars(),
        pl.col("title").str.extract(r"^(\d{4})[-_]", 1).cast(pl.Int64, strict=False).alias("anio"),
        pl.col("subcarpeta").fill_null("sin-marca").str.to_lowercase().alias("marca"),
    )

    # 1) Tabla documentos (uno por cada manual/csv)
    docs = df.select(["document_id", "title", "source", "marca", "anio"]).unique("document_id")

    # 2) Tabla fragmentos (solo texto, sin imágenes)
    es_texto = pl.col("image_id").is_null() if "image_id" in df.columns else pl.lit(True)
    frags = df.filter(es_texto).select([
        "id",
        "document_id",
        pl.col("page") if "page" in df.columns else pl.lit(None).alias("page"),
        pl.col("row") if "row" in df.columns else pl.lit(None).alias("row"),
        "content",
    ]).unique("id")

    # 3) Tabla imagenes (solo si el lote trae imágenes)
    if "image_id" in df.columns:
        imgs = df.filter(pl.col("image_id").is_not_null()).select(
            ["id", "document_id", "page", "image_id", "image_path"]
        ).unique("id")
    else:
        imgs = pl.DataFrame()

    return docs.rows(), frags.rows(), imgs.rows()


@task
def guardar_en_postgres(docs: list[tuple], frags: list[tuple], imgs: list[tuple]) -> None:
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


@flow(name="rag-kafka-to-postgres")
def kafka_to_postgres() -> None:
    """Lee mensajes de Kafka, los limpia con Polars y los guarda en PostgreSQL."""
    # Crear las tablas si todavía no existen
    with psycopg.connect(POSTGRES_URL) as conn:
        conn.execute(SCHEMA_SQL.read_text(encoding="utf-8"))

    # Conectarse a Kafka
    consumer = Consumer({
        "bootstrap.servers": KAFKA_URL,
        "group.id": "enginex-postgres",
        "auto.offset.reset": "earliest",
    })
    consumer.subscribe([KAFKA_TOPIC])
    print(f"Escuchando '{KAFKA_TOPIC}' en {KAFKA_URL} -> PostgreSQL")

    try:
        while True:
            # Leer hasta 500 mensajes de golpe (espera máximo 2 segundos)
            lote = consumer.consume(num_messages=500, timeout=2.0)
            mensajes = [json.loads(m.value().decode("utf-8")) for m in lote if m and not m.error()]

            if not mensajes:
                continue

            docs, frags, imgs = limpiar_datos(mensajes)
            guardar_en_postgres(docs, frags, imgs)
            print(f"Guardados: {len(docs)} docs, {len(frags)} fragmentos, {len(imgs)} imágenes")
    except KeyboardInterrupt:
        print("Consumidor detenido.")
    finally:
        consumer.close()


if __name__ == "__main__":
    kafka_to_postgres()
