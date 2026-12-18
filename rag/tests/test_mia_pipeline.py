import asyncio
import json
import os
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError

from rag.api import (
    ElegirAnio,
    Pregunta,
    PreguntaChat,
    abrir_imagen,
    consultar_historial,
    resolver_pregunta,
    responder_chat_progreso,
)


class TestMiaSecurity(unittest.TestCase):
    def test_historial_requires_configured_bearer_token(self):
        with patch.dict(os.environ, {"ENGINEX_HISTORY_ADMIN_TOKEN": ""}, clear=False):
            with self.assertRaises(HTTPException) as ctx:
                consultar_historial(authorization="Bearer secret")
            self.assertEqual(ctx.exception.status_code, 404)

        with patch.dict(os.environ, {"ENGINEX_HISTORY_ADMIN_TOKEN": "top-secret"}, clear=False):
            with self.assertRaises(HTTPException) as ctx_missing:
                consultar_historial(authorization="")
            self.assertEqual(ctx_missing.exception.status_code, 403)

            with self.assertRaises(HTTPException) as ctx_wrong:
                consultar_historial(authorization="Bearer wrong")
            self.assertEqual(ctx_wrong.exception.status_code, 403)

            with patch("rag.api.peticion", return_value={"hits": {"hits": []}}) as mock_es:
                res = consultar_historial(authorization="Bearer top-secret")
                self.assertEqual(res, [])
                mock_es.assert_called_once()

    def test_abrir_imagen_blocks_path_traversal(self):
        with self.assertRaises(HTTPException) as ctx:
            abrir_imagen("..", "..", "etc/passwd")
        self.assertEqual(ctx.exception.status_code, 404)

    def test_pregunta_validation_bounds(self):
        with self.assertRaises(ValidationError):
            Pregunta(pregunta="", marca="Mazda", modelo="CX-30", anio=2026)
        with self.assertRaises(ValidationError):
            Pregunta(pregunta="x" * 1001, marca="Mazda", modelo="CX-30", anio=2026)
        with self.assertRaises(ValidationError):
            Pregunta(pregunta="TPMS?", marca="Mazda", modelo="CX-30", anio=1800)


class TestMiaExplainabilityAndRobustness(unittest.TestCase):
    def test_resolver_pregunta_ambiguous_year_returns_elegir_anio(self):
        datos = Pregunta(pregunta="¿Qué es el TPMS?", marca="Mazda", modelo="CX-30", anio=None)
        with patch("rag.api.manuales_del_modelo", return_value={2023: {"cx-30"}, 2026: {"cx-30"}}):
            res = resolver_pregunta(datos)
        self.assertIsInstance(res, ElegirAnio)
        self.assertEqual(res.anios, [2026, 2023])

    def test_resolver_pregunta_sin_manual(self):
        datos = Pregunta(pregunta="¿Qué es el TPMS?", marca="Mazda", modelo="CX-99", anio=2099)
        with patch("rag.api.manuales_del_modelo", return_value={}), \
             patch("rag.api.consulta_en_ingles", return_value="What is TPMS?"), \
             patch("rag.api.obtener_embedder", return_value=object()), \
             patch("rag.api.recuperar_documentos", return_value=[]), \
             patch("rag.api.ampliar_contexto", return_value=[]), \
             patch("rag.api._preparar_imagenes", return_value=[]), \
             patch("rag.api.responder_con_fuentes", return_value=("", [])):
            res = resolver_pregunta(datos, castellano=True)
        self.assertEqual(res.estado, "sin_manual")
        self.assertIn("No encontré un manual", res.respuesta)

    def test_resolver_pregunta_filters_invalid_citations_and_preserves_recuperados(self):
        datos = Pregunta(pregunta="What does TPMS do?", marca="Mazda", modelo="CX-30", anio=2026)
        docs = [
            {"manual": "mazda/2026-cx-30.pdf", "page": 219, "text": "TPMS monitors tire air pressure.", "puntuacion": 1.67},
            {"manual": "mazda/2026-cx-30.pdf", "page": 220, "text": "Additional TPMS warning details.", "puntuacion": 1.42},
        ]
        fuentes_llm = [{"manual": "mazda/2026-cx-30.pdf", "pagina": 219}]
        fases = []
        with patch("rag.api.manuales_del_modelo", return_value={2026: {"cx-30"}}), \
             patch("rag.api.obtener_embedder", return_value=object()), \
             patch("rag.api.recuperar_documentos", return_value=docs), \
             patch("rag.api.ampliar_contexto", return_value=docs), \
             patch("rag.api._preparar_imagenes", return_value=[]), \
             patch("rag.api.imagenes_de_pagina", return_value=[]), \
             patch("rag.api.responder_con_fuentes", return_value=("Monitors tire pressure [F1] and more [F9].", fuentes_llm)):
            res = resolver_pregunta(datos, avisar=fases.append)

        self.assertEqual(res.estado, "respondida")
        self.assertIn("[F1]", res.respuesta)
        self.assertNotIn("[F9]", res.respuesta)
        self.assertEqual(len(res.fuentes), 1)
        self.assertEqual(len(res.recuperados), 2)
        self.assertTrue(res.recuperados[0].citada)
        self.assertFalse(res.recuperados[1].citada)
        self.assertEqual(res.recuperados[0].puntuacion, 1.67)
        self.assertEqual(fases[0]["fase"], "buscando")
        self.assertEqual(fases[-1]["fase"], "escribiendo")

    def test_respuesta_progreso_conserva_los_campos_del_evento(self):
        datos = PreguntaChat(pregunta="¿Qué es el TPMS?", marca="Mazda", modelo="CX-30")
        progreso = {"fase": "buscando", "detalle": "Buscando manuales del Mazda CX-30"}

        def responder(datos, *, avisar):
            avisar(progreso)
            return ElegirAnio(anios=[2026, 2023])

        async def leer_eventos():
            respuesta = responder_chat_progreso(datos)
            return [json.loads(linea) async for linea in respuesta.body_iterator]

        with patch("rag.api._responder_chat", side_effect=responder):
            eventos = asyncio.run(leer_eventos())
        self.assertEqual(eventos, [progreso, {"resultado": {"estado": "elegir_anio", "anios": [2026, 2023]}}])


class TestBenchmarkPauseIntegration(unittest.TestCase):
    def test_llama_activo_verifica_modelo_en_servidor(self):
        import io
        from rag.asistente import servidor_llama

        class FakeResp(io.BytesIO):
            status = 200
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False

        payload_otro = json.dumps({"data": [{"id": "/modelos/chat/Muse-Glimmer-30B-UD-Q6_K_XL.gguf"}]}).encode()
        payload_ok = json.dumps({"data": [{"id": "/modelos/chat/Qwen4-35B-A3B-UD-Q4_K_XL.gguf"}]}).encode()
        payload_split = json.dumps({"data": [{"id": "/modelos/chat/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf"}]}).encode()

        with patch.object(servidor_llama, "llama_pid", return_value=None):
            with patch.object(servidor_llama, "urlopen", return_value=FakeResp(payload_otro)):
                self.assertFalse(servidor_llama.llama_activo(modelo="Qwen4-35B-A3B-UD-Q4_K_XL.gguf"))
            with patch.object(servidor_llama, "urlopen", return_value=FakeResp(payload_ok)):
                self.assertTrue(servidor_llama.llama_activo(modelo="Qwen4-35B-A3B-UD-Q4_K_XL.gguf"))
            with patch.object(servidor_llama, "urlopen", return_value=FakeResp(payload_split)):
                self.assertTrue(servidor_llama.llama_activo(modelo="Qwen4-35B-A3B-UD-Q4_K_XL.gguf"))

    def test_benchmark_control_url_deriva_puerto_de_llama_url(self):
        from rag.asistente import servidor_llama

        with patch.object(servidor_llama, "LLAMA_URL", "http://host.docker.internal:11435"), \
             patch.dict(os.environ, {"BENCHMARK_CONTROL_URL": "", "BENCHMARK_CONTROL_PORT": "11436"}, clear=False):
            self.assertEqual(servidor_llama.benchmark_control_url(), "http://host.docker.internal:11436")

    def test_benchmark_control_pausar_y_reanudar(self):
        from modelos_chat.benchmark import benchmark

        with patch.object(benchmark, "parar_llama"), \
             patch.object(benchmark, "precargar_modelo"):
            estado = benchmark._solicitar_pausa_web(ttl=30.0, cargar_chatbot=False, esperar=True)
            self.assertTrue(estado["pausa_web"])
            self.assertTrue(benchmark._pausa_web_activa())

            estado_fin = benchmark._liberar_pausa_web()
            self.assertFalse(estado_fin["pausa_web"])
            self.assertFalse(benchmark._pausa_web_activa())


if __name__ == "__main__":
    unittest.main()
