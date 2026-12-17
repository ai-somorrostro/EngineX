import json
import os
from threading import Lock

from confluent_kafka import Producer

KAFKA_BOOTSTRAP_SERVERS = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
KAFKA_TOPIC = os.getenv("KAFKA_TOPIC", "rag-chunks")


_ENVIO = Lock()


def crear_producer() -> Producer:
    """Crea un productor de Kafka apuntando al broker configurado."""
    return Producer({"bootstrap.servers": KAFKA_BOOTSTRAP_SERVERS, "acks": "all"})


def publicar_chunks(
    producer: Producer,
    chunks: list[dict],
    subcarpeta: str = "",
    topic: str = KAFKA_TOPIC,
) -> int:
    """Publica una lista de chunks en formato JSON al topic de Kafka."""
    encolados = 0
    errores = []

    def confirmar(error, mensaje):
        if error is not None:
            errores.append(str(error))

    with _ENVIO:
        try:
            for chunk in chunks:
                payload = {**chunk, "subcarpeta": subcarpeta}
                producer.produce(
                    topic=topic,
                    key=str(chunk["id"]).encode("utf-8"),
                    value=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    on_delivery=confirmar,
                )
                encolados += 1
                producer.poll(0)
        finally:
            sin_confirmar = producer.flush(timeout=10)
    if sin_confirmar or errores:
        raise RuntimeError(
            f"Kafka: {sin_confirmar} envíos pendientes y {len(errores)} fallidos"
            + (f". Primer error: {errores[0]}" if errores else "")
        )
    return encolados
