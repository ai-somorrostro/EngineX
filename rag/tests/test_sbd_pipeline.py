import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

import psycopg

from rag.kafka_producer import publicar_chunks
from rag.kafka_to_postgres import (
    confirmar_lote,
    fallo_transitorio,
    limpiar_datos,
    separar_eventos,
)
from rag.loader import csv_sections


def _fake_kafka_msg(payload: bytes | None, topic="rag-chunks", partition=0, offset=0, error=None):
    msg = MagicMock()
    msg.value.return_value = payload
    msg.topic.return_value = topic
    msg.partition.return_value = partition
    msg.offset.return_value = offset
    msg.error.return_value = error
    return msg


class TestPolarsCleaning(unittest.TestCase):
    def test_csv_sections_normalizes_nulls_whitespace_and_duplicates(self):
        csv_content = (
            " make , model , yearFrom , engineFuelType \n"
            " MAZDA , CX-5   Turbo , 2026 , Gasoline \n"
            " MAZDA , CX-5\tTurbo , 2026 , Gasoline \n"
            " , , NA , null \n"
            " AUDI , A3 , N/A , None \n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "catalogo.csv"
            csv_path.write_text(csv_content, encoding="utf-8")
            sections = list(csv_sections(csv_path))

        self.assertEqual(len(sections), 2)
        self.assertIn("make: MAZDA", sections[0][0])
        self.assertIn("model: CX-5 Turbo", sections[0][0])
        self.assertNotIn("N/A", sections[1][0])
        self.assertNotIn("None", sections[1][0])

    def test_limpiar_datos_handles_incomplete_invalid_years_and_duplicates(self):
        mensajes = [
            {
                "id": "docs/mazda/2022_cx-3.pdf#p1-1",
                "document_id": "docs/mazda/2022_cx-3.pdf",
                "title": "2022_cx-3",
                "source": "manual_pdf",
                "content": "Texto   con   espacios\n\nmultiples",
                "subcarpeta": "  MAZDA  ",
                "page": 1,
                "row": None,
                "image_id": None,
                "image_path": None,
            },
            # Duplicado exacto de fragmento
            {
                "id": "docs/mazda/2022_cx-3.pdf#p1-1",
                "document_id": "docs/mazda/2022_cx-3.pdf",
                "title": "2022_cx-3",
                "source": "manual_pdf",
                "content": "Texto duplicado",
                "subcarpeta": "MAZDA",
                "page": 1,
                "row": None,
                "image_id": None,
                "image_path": None,
            },
            # Año fuera de rango (9999) + subcarpeta vacía -> anio=None, marca='sin-marca'
            {
                "id": "csv/test.csv#r1-1",
                "document_id": "csv/test.csv",
                "title": "9999_futuro",
                "source": "csv_datos",
                "content": "Fila CSV",
                "subcarpeta": "",
                "page": None,
                "row": 1,
                "image_id": None,
                "image_path": None,
            },
            # Imagen asociada al primer documento
            {
                "id": "docs/mazda/2022_cx-3.pdf#p1-img-abc-1",
                "document_id": "docs/mazda/2022_cx-3.pdf",
                "title": "2022_cx-3",
                "source": "manual_pdf",
                "content": "![img](x.png)",
                "subcarpeta": "mazda",
                "page": 1,
                "row": None,
                "image_id": "abc",
                "image_path": "../../images/mazda/cx-3/imagen-abc.png",
            },
        ]
        docs, frags, imgs = limpiar_datos.fn(mensajes)

        self.assertEqual(len(docs), 2)
        docs_by_id = {d[0]: d for d in docs}
        self.assertEqual(docs_by_id["docs/mazda/2022_cx-3.pdf"][3], "mazda")
        self.assertEqual(docs_by_id["docs/mazda/2022_cx-3.pdf"][4], 2022)
        self.assertEqual(docs_by_id["csv/test.csv"][3], "sin-marca")
        self.assertIsNone(docs_by_id["csv/test.csv"][4])

        self.assertEqual(len(frags), 2)
        self.assertEqual(frags[0][4], "Texto con espacios multiples")
        self.assertEqual(len(imgs), 1)


class TestKafkaValidationAndDelivery(unittest.TestCase):
    def test_separar_eventos_routes_invalid_json_and_incomplete_records(self):
        valid_payload = json.dumps({
            "id": "doc#p1-1",
            "document_id": "doc.pdf",
            "title": "2024_mazda3",
            "source": "manual_pdf",
            "content": "Contenido válido",
            "page": 1,
        }).encode("utf-8")

        lote = [
            _fake_kafka_msg(valid_payload, offset=10),
            _fake_kafka_msg(b"{json-corrupto", offset=11),
            _fake_kafka_msg(b"\xff\xfe", offset=12),
            _fake_kafka_msg(None, offset=13),
            _fake_kafka_msg(json.dumps(["no", "es", "dict"]).encode("utf-8"), offset=14),
            _fake_kafka_msg(json.dumps({"id": "x", "title": "t"}).encode("utf-8"), offset=15),
            _fake_kafka_msg(json.dumps({
                "id": "img1", "document_id": "doc.pdf", "title": "t",
                "source": "manual_pdf", "content": "c", "image_id": "abc",
            }).encode("utf-8"), offset=16),
        ]

        validos, rechazados = separar_eventos(lote)
        self.assertEqual(len(validos), 1)
        self.assertEqual(len(rechazados), 6)
        motivos = [r[3] for r in rechazados]
        self.assertEqual(motivos[0], "JSON no válido")
        self.assertEqual(motivos[1], "JSON no válido")
        self.assertEqual(motivos[2], "mensaje vacío")
        self.assertEqual(motivos[3], "el JSON no es un objeto")
        self.assertEqual(motivos[4], "faltan identificadores, título o fuente")
        self.assertEqual(motivos[5], "imagen sin página o referencia válida")

    def test_publicar_chunks_raises_on_delivery_error_or_unflushed(self):
        producer = MagicMock()
        producer.flush.return_value = 1
        with self.assertRaises(RuntimeError):
            publicar_chunks(producer, [{"id": "1", "content": "a"}], subcarpeta="mazda")

        def fake_produce(*args, **kwargs):
            kwargs["on_delivery"]("Broker timeout", None)

        producer.flush.return_value = 0
        producer.produce.side_effect = fake_produce
        with self.assertRaises(RuntimeError):
            publicar_chunks(producer, [{"id": "1", "content": "a"}], subcarpeta="mazda")

    def test_confirmar_lote_commits_highest_offset_per_partition(self):
        consumer = MagicMock()
        lote = [
            _fake_kafka_msg(b"{}", partition=0, offset=5),
            _fake_kafka_msg(b"{}", partition=0, offset=8),
            _fake_kafka_msg(b"{}", partition=1, offset=2),
        ]
        tp0 = MagicMock(error=None)
        tp1 = MagicMock(error=None)
        consumer.commit.return_value = [tp0, tp1]

        confirmar_lote(consumer, lote)
        consumer.commit.assert_called_once()
        offsets = consumer.commit.call_args.kwargs["offsets"]
        self.assertEqual({(o.topic, o.partition, o.offset) for o in offsets}, {
            ("rag-chunks", 0, 9),
            ("rag-chunks", 1, 3),
        })
        self.assertFalse(consumer.commit.call_args.kwargs["asynchronous"])


class TestPrefectRetryPolicy(unittest.TestCase):
    def test_fallo_transitorio_classification(self):
        state_op = MagicMock()
        state_op.result.side_effect = psycopg.OperationalError("connection refused")
        self.assertTrue(fallo_transitorio(state_op))

        state_val = MagicMock()
        state_val.result.side_effect = ValueError("bad data")
        self.assertFalse(fallo_transitorio(state_val))


if __name__ == "__main__":
    unittest.main()
