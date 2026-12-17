"""Prueba reproducible con un topic, un grupo y un esquema SQL aislados."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import psycopg
from confluent_kafka import Consumer
from confluent_kafka.admin import AdminClient, NewTopic
from prefect import flow, runtime
from psycopg import sql
from psycopg.conninfo import make_conninfo

from rag import kafka_to_postgres as ingesta
from rag.kafka_producer import crear_producer, publicar_chunks
from rag.run_chunking import process_file


@flow(name="sbd-validacion-kafka-postgres")
def validar():
    nombre = "sbd_validacion_" + uuid4().hex[:12]
    base = ingesta.POSTGRES_URL
    with psycopg.connect(base) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(nombre)))
    ingesta.POSTGRES_URL = make_conninfo(base, options=f"-c search_path={nombre}")
    with psycopg.connect(ingesta.POSTGRES_URL) as conn:
        conn.execute(ingesta.SCHEMA_SQL.read_text(encoding="utf-8"))
    admin = AdminClient({"bootstrap.servers": ingesta.KAFKA_URL})
    admin.create_topics([NewTopic(nombre, 1, 1)])[nombre].result(15)
    productor = crear_producer()
    # La task real genera Markdown limpio a partir de un CSV de ensayo.
    with TemporaryDirectory() as carpeta:
        raiz = Path(carpeta)
        csv = raiz / "2026_prueba.csv"
        csv.write_text("modelo,potencia\n CX-30 ,150\n CX-30 ,150\n", encoding="utf-8")
        markdown = raiz / "markdown" / "mazda" / "2026_prueba.md"
        cantidad = process_file(csv, markdown, "csv_datos", "csv/2026_prueba.csv", None, 800, 100,
                                 producer=productor, topic=nombre)
        assert cantidad == 1 and "CX-30" in markdown.read_text(encoding="utf-8")
    evento = {"id":"ejemplo#r1-1", "document_id":"ejemplo", "title":"sin_anio",
              "source":"csv_datos", "row":1, "content":" Mazda    CX-30 "}
    assert publicar_chunks(productor, [evento, evento], topic=nombre) == 2
    productor.produce(nombre, b"{json roto")
    assert productor.flush(10) == 0
    consumidor = Consumer({"bootstrap.servers":ingesta.KAFKA_URL, "group.id":nombre,
                           "auto.offset.reset":"earliest", "enable.auto.commit":False,
                           "enable.auto.offset.store":False})
    consumidor.subscribe([nombre])
    try:
        lote = []
        for _ in range(10):
            lote.extend(consumidor.consume(4-len(lote), timeout=2))
            if len(lote) == 4:
                break
        assert len(lote) == 4
        validos, rechazados = ingesta.separar_eventos(lote)
        assert len(validos) == 3 and len(rechazados) == 1
        docs, frags, imgs = ingesta.limpiar_datos(validos)
        # Provoca un fallo transitorio en el primer intento de conexión de la task.
        conectar = psycopg.connect
        intentos = []
        def conectar_con_fallo(*args, **kwargs):
            intentos.append(1)
            if len(intentos) == 1:
                from confluent_kafka import TopicPartition
                antes = consumidor.committed([TopicPartition(nombre, 0)], timeout=5)[0]
                assert antes.offset < 0
                print("Fallo controlado: offset pendiente antes de persistir")
                raise psycopg.OperationalError("Falló la conexión de forma controlada")
            return conectar(*args, **kwargs)
        ingesta.psycopg.connect = conectar_con_fallo
        try:
            ingesta.guardar_en_postgres(docs, frags, imgs, rechazados)
        finally:
            ingesta.psycopg.connect = conectar
        assert len(intentos) == 2
        # Simula la repetición del lote tras una caída entre SQL y el commit.
        ingesta.guardar_en_postgres(docs, frags, imgs, rechazados)
        with psycopg.connect(ingesta.POSTGRES_URL) as conn:
            resultado = conn.execute(
                "SELECT d.marca,d.anio,f.contenido FROM documentos d JOIN fragmentos f USING(document_id)"
            ).fetchall()
            cuarentena = conn.execute("SELECT motivo FROM ingesta_rechazos").fetchall()
        assert sorted(resultado) == [("mazda", 2026, "modelo: CX-30 potencia: 150"),
                                     ("sin-marca", None, "Mazda CX-30")]
        assert cuarentena == [("JSON no válido",)]
        ingesta.confirmar_lote(consumidor, lote)
        from confluent_kafka import TopicPartition
        confirmado = consumidor.committed([TopicPartition(nombre, 0)], timeout=5)[0]
        assert confirmado.offset == 4
        print(json.dumps({"flow_run_id":str(runtime.flow_run.id), "topic_y_esquema":nombre,
                          "markdown":cantidad, "mensajes":len(lote), "filas_sql":resultado,
                          "rechazos":cuarentena, "intentos_sql":len(intentos),
                          "offset_confirmado":confirmado.offset}, ensure_ascii=False))
    finally:
        consumidor.close()
        ingesta.POSTGRES_URL = base


if __name__ == "__main__":
    validar()
