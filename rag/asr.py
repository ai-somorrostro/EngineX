import gc
import io
import json
import os
import wave
from pathlib import Path
from threading import Lock

import numpy as np
import torch
import torch.nn.functional as F
from safetensors.torch import load_file
from transformers import Qwen3ASRConfig, Qwen3ASRForConditionalGeneration, Qwen3ASRProcessor

DEFAULT_MODELO_ASR = Path(__file__).resolve().parent.parent / "modelos" / "audio-texto" / "Qwen3-ASR-1.7B"
MODELO_ASR = Path(os.getenv("ASR_MODEL_DIR", DEFAULT_MODELO_ASR))
MUESTREO_OBJETIVO = 16000
DURACION_MINIMA_S = 0.25
RMS_SILENCIO = 0.002

_PREFIJOS_REMAPEO = (
    ("thinker.audio_tower.proj1.", "model.multi_modal_projector.linear_1."),
    ("thinker.audio_tower.proj2.", "model.multi_modal_projector.linear_2."),
    ("thinker.audio_tower.", "model.audio_tower."),
    ("thinker.model.", "model.language_model."),
    ("thinker.lm_head.", "lm_head."),
)

_lock_carga = Lock()
_lock_inferencia = Lock()
_modelo = None
_procesador = None
_dispositivo = None
_dtype = None


def _remapear_clave(clave: str) -> str | None:
    for origen, destino in _PREFIJOS_REMAPEO:
        if clave.startswith(origen):
            return destino + clave[len(origen):]
    return None


def liberar_asr():
    global _modelo, _procesador, _dispositivo, _dtype
    with _lock_carga, _lock_inferencia:
        if _modelo is None and _procesador is None:
            return
        _modelo = _procesador = _dispositivo = _dtype = None
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def cargar_asr():
    """Carga Qwen3-ASR-1.7B una sola vez en GPU (bfloat16) o CPU si no hay CUDA."""
    global _modelo, _procesador, _dispositivo, _dtype
    if _modelo is not None:
        return _modelo, _procesador, _dispositivo, _dtype

    with _lock_carga:
        if _modelo is not None:
            return _modelo, _procesador, _dispositivo, _dtype

        if not MODELO_ASR.is_dir():
            raise FileNotFoundError(f"No se encontró el modelo ASR en {MODELO_ASR}")

        cfg_data = json.loads((MODELO_ASR / "config.json").read_text(encoding="utf-8"))
        tc = cfg_data["thinker_config"]
        cfg = Qwen3ASRConfig(
            audio_config={**tc["audio_config"], "model_type": "qwen3_asr_encoder"},
            text_config=tc["text_config"],
            audio_token_id=tc["audio_token_id"],
        )

        # Instanciar en CPU primero mantiene inicializados los buffers no persistentes (rotary inv_freq).
        modelo = Qwen3ASRForConditionalGeneration(cfg)
        pesos = {}
        for shard in sorted(MODELO_ASR.glob("*.safetensors")):
            for clave, tensor in load_file(str(shard), device="cpu").items():
                nueva = _remapear_clave(clave)
                if nueva is not None:
                    pesos[nueva] = tensor

        modelo.load_state_dict(pesos, strict=True, assign=True)
        dispositivo = "cuda:0" if torch.cuda.is_available() else "cpu"
        dtype = torch.bfloat16 if dispositivo.startswith("cuda") else torch.float32
        modelo = modelo.to(device=dispositivo, dtype=dtype).eval()
        procesador = Qwen3ASRProcessor.from_pretrained(str(MODELO_ASR))

        _modelo = modelo
        _procesador = procesador
        _dispositivo = dispositivo
        _dtype = dtype
        return _modelo, _procesador, _dispositivo, _dtype


def leer_wav_mono_16k(wav_bytes: bytes) -> tuple[np.ndarray, float]:
    """Decodifica WAV PCM a float32 mono 16 kHz y devuelve (muestras, rms)."""
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            if wf.getcomptype() != "NONE":
                raise ValueError("Solo se admite WAV PCM sin compresión.")
            sr = wf.getframerate()
            ch = wf.getnchannels()
            sw = wf.getsampwidth()
            n_frames = wf.getnframes()
            raw = wf.readframes(n_frames)
    except (wave.Error, EOFError) as error:
        raise ValueError("El archivo de audio no es un WAV válido.") from error

    if n_frames == 0 or not raw:
        return np.zeros(0, dtype=np.float32), 0.0

    if sw == 1:
        audio = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif sw == 2:
        audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    elif sw == 4:
        audio = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
    else:
        raise ValueError(f"Formato WAV no soportado ({sw * 8} bits por muestra).")

    if ch > 1:
        audio = audio.reshape(-1, ch).mean(axis=1)

    rms = float(np.sqrt(np.mean(audio * audio))) if audio.size else 0.0
    if sr != MUESTREO_OBJETIVO and audio.size:
        n = int(round(len(audio) * MUESTREO_OBJETIVO / sr))
        if n > 0:
            audio = np.interp(
                np.linspace(0, len(audio), n, endpoint=False),
                np.arange(len(audio)),
                audio,
            ).astype(np.float32)

    return audio, rms


def transcribir_wav(wav_bytes: bytes, idioma: str = "Spanish") -> str:
    """Transcribe un clip WAV PCM a texto usando Qwen3-ASR-1.7B."""
    audio, rms = leer_wav_mono_16k(wav_bytes)
    duracion = len(audio) / MUESTREO_OBJETIVO
    if duracion < DURACION_MINIMA_S or rms < RMS_SILENCIO:
        return ""

    modelo, procesador, dispositivo, dtype = cargar_asr()
    prompt = (
        "<|im_start|>system\n<|im_end|>\n"
        "<|im_start|>user\n<|audio_start|><|audio_pad|><|audio_end|><|im_end|>\n"
        f"<|im_start|>assistant\nlanguage {idioma}<asr_text>"
    )
    with _lock_inferencia:
        entradas = procesador(text=prompt, audio=audio, return_tensors="pt")
        chunk_len = int(modelo.config.audio_config.n_window) * 2
        pad = (-entradas["input_features"].shape[-1]) % chunk_len
        if pad:
            entradas["input_features"] = F.pad(entradas["input_features"], (0, pad))
            entradas["input_features_mask"] = F.pad(entradas["input_features_mask"], (0, pad))
        entradas = entradas.to(dispositivo, dtype=dtype)
        with torch.inference_mode():
            salida = modelo.generate(**entradas, max_new_tokens=256)
        tokens_nuevos = salida[:, entradas["input_ids"].shape[1]:]
        texto = procesador.batch_decode(tokens_nuevos, skip_special_tokens=True)[0].strip()

    if "<asr_text>" in texto:
        texto = texto.split("<asr_text>", 1)[1].strip()
    return texto
