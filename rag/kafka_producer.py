import json
import os

from confluent_kafka import Producer

KAFKA_BOOTSTRAP_SERVERS = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
KAFKA_TOPIC = os.getenv("KAFKA_TOPIC", "rag-chunks")


def crear_producer() -> Producer:
    """Crea un productor de Kafka apuntando al broker configurado."""
    return Producer({"bootstrap.servers": KAFKA_BOOTSTRAP_SERVERS})


def publicar_chunks(
    producer: Producer,
    chunks: list[dict],
    subcarpeta: str = "",
    topic: str = KAFKA_TOPIC,
) -> int:
    """Publica una lista de chunks en formato JSON al topic de Kafka."""
    enviados = 0
    for chunk in chunks:
        payload = {**chunk, "subcarpeta": subcarpeta}
        producer.produce(
            topic=topic,
            key=str(chunk["id"]).encode("utf-8"),
            value=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        )
        enviados += 1
    producer.flush(timeout=10)
    return enviados
