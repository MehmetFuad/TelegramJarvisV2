"""JARVIS ses motoru — yerel Piper TTS (`tr_TR-fahrettin-medium`).

- Tek motor: **Piper** (CPU, `use_cuda=False`, 0 GPU). Model yereldir; internet
  yalnızca ilk indirmede (60 MB) gerekir. Cikti 22.05 kHz MP3 (lameenc).
- Ses tamamen yerel Piper (Fahrettin) ile uretilir.
- Konusma hizi `JARVIS_TTS_SPEED` (varsayilan 0.90 = normalin %90'i, yani biraz
  yavas). 1.0 = normal.
- Model ilk kullanimda `data/piper/` altina indirilir; sonra tamamen cevrimdisi.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import threading
import time
from collections import OrderedDict
from pathlib import Path

import requests

from config import BASE_DIR, settings

log = logging.getLogger("jarvis.voice")

MODEL_NAME = "tr_TR-fahrettin-medium.onnx"
MODEL_URL = ("https://huggingface.co/csukuangfj/vits-piper-tr_TR-fahrettin-medium"
             "/resolve/main")
DEFAULT_SPEED = 0.90
MAX_TEXT = 1200
CHUNK_CHARS = 400
SILENCE_SECONDS = 0.12
CACHE_SIZE = 24

_CACHE: "OrderedDict[str, bytes]" = OrderedDict()
_INTRO_CACHE: dict = {"key": "", "data": b""}
_VOICE = {"voice": None, "ready": False, "started": False,
          "error": "", "sample_rate": 22050}
_VOICE_LOCK = threading.Lock()
_SYNTH_LOCK = threading.Lock()


# --- Model / ses yukleme ---------------------------------------------------

def _model_path() -> Path:
    raw = (getattr(settings, "piper_model", "") or "").strip().strip('"')
    if not raw:
        raw = str(settings.data_dir / "piper" / MODEL_NAME)
    path = Path(os.path.expandvars(os.path.expanduser(raw)))
    if not path.is_absolute():
        path = BASE_DIR / path
    return path


def _config_path(model: Path) -> Path:
    return Path(str(model) + ".json")


def _download(url: str, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_suffix(destination.suffix + ".part")
    log.info("Piper modeli indiriliyor: %s", destination.name)
    with requests.get(url, stream=True, timeout=300) as resp:
        resp.raise_for_status()
        with open(temp, "wb") as handle:
            for chunk in resp.iter_content(1024 * 256):
                if chunk:
                    handle.write(chunk)
    os.replace(temp, destination)


def _ensure_model() -> tuple[Path, Path]:
    model = _model_path()
    config = _config_path(model)
    if not model.is_file() or model.stat().st_size < 1_000_000:
        _download(f"{MODEL_URL}/{model.name}", model)
    if not config.is_file() or config.stat().st_size < 100:
        _download(f"{MODEL_URL}/{config.name}", config)
    return model, config


def _load_voice() -> None:
    from piper import PiperVoice

    model, config = _ensure_model()
    voice = PiperVoice.load(str(model), config_path=str(config), use_cuda=False)
    sample_rate = int(getattr(voice.config, "sample_rate", 22050) or 22050)
    with _VOICE_LOCK:
        _VOICE.update({"voice": voice, "ready": True, "sample_rate": sample_rate})
    log.info("Piper sesi hazir: Fahrettin (%d Hz, CPU).", sample_rate)


def _voice_worker() -> None:
    try:
        _load_voice()
    except Exception as exc:  # noqa: BLE001
        _VOICE["error"] = str(exc)
        log.warning("Piper sesi yuklenemedi: %s", exc)


def _ensure_voice() -> None:
    with _VOICE_LOCK:
        if _VOICE["started"] or _VOICE["ready"]:
            return
        _VOICE["started"] = True
    threading.Thread(target=_voice_worker, name="jarvis-piper",
                     daemon=True).start()


def _wait_voice_ready(timeout: float = 15.0) -> None:
    deadline = time.time() + max(1.0, float(timeout))
    while time.time() < deadline:
        if _VOICE["ready"] or _VOICE["error"]:
            return
        time.sleep(0.1)


def warmup() -> None:
    _ensure_voice()


# --- Durum -----------------------------------------------------------------

def engine_name() -> str:
    return "piper"


def ready() -> bool:
    return bool(_VOICE["ready"])


def available() -> bool:
    import importlib.util

    return importlib.util.find_spec("piper") is not None


def clone_available() -> bool:
    return ready()


# --- Sentez ----------------------------------------------------------------

def _speed() -> float:
    try:
        value = float(getattr(settings, "tts_speed", DEFAULT_SPEED) or DEFAULT_SPEED)
    except (TypeError, ValueError):
        value = DEFAULT_SPEED
    return max(0.5, min(2.0, value))


def _split_chunks(text: str, max_chars: int) -> list[str]:
    text = (text or "").strip()
    if not text:
        return []
    max_chars = max(80, int(max_chars))
    sentences = re.split(r"(?<=[.!?…])\s+", text)
    chunks: list[str] = []
    current = ""
    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue
        if len(current) + len(sentence) + 1 <= max_chars:
            current = (current + " " + sentence).strip()
        else:
            if current:
                chunks.append(current)
            while len(sentence) > max_chars:
                chunks.append(sentence[:max_chars])
                sentence = sentence[max_chars:]
            current = sentence.strip()
    if current:
        chunks.append(current)
    return chunks or [text[:max_chars]]


def _synthesize_sync(text: str, speed: float) -> bytes:
    import lameenc
    import numpy as np
    from piper import SynthesisConfig

    with _VOICE_LOCK:
        voice = _VOICE["voice"]
        sample_rate = int(_VOICE["sample_rate"] or 22050)
    if voice is None:
        return b""
    length_scale = 1.0 / max(0.5, min(2.0, speed))
    syn_config = SynthesisConfig(length_scale=length_scale, normalize_audio=True)
    if not _SYNTH_LOCK.acquire(timeout=30):
        return b""
    try:
        pcm = bytearray()
        silence = np.zeros(int(sample_rate * SILENCE_SECONDS),
                           dtype=np.int16).tobytes()
        for chunk in _split_chunks(text, CHUNK_CHARS):
            for audio_chunk in voice.synthesize(chunk, syn_config=syn_config):
                data = getattr(audio_chunk, "audio_int16_bytes", b"")
                if data:
                    pcm.extend(data)
            pcm.extend(silence)
        if not pcm:
            return b""
        encoder = lameenc.Encoder()
        encoder.set_bit_rate(96)
        encoder.set_in_sample_rate(sample_rate)
        encoder.set_channels(1)
        encoder.set_quality(2)
        return bytes(encoder.encode(bytes(pcm)) + encoder.flush())
    finally:
        _SYNTH_LOCK.release()


async def synthesize(text: str, rate: str | None = None,
                     pitch: str | None = None) -> bytes:
    """Metni Fahrettin sesiyle MP3 olarak dondurur (bellekte).

    `rate`/`pitch` eski API uyumlulugu icin kabul edilir; hiz `JARVIS_TTS_SPEED`.
    """
    text = (text or "").strip()
    if not text:
        return b""
    text = text[:MAX_TEXT]
    speed = _speed()
    key = hashlib.sha256(f"{speed}|{text}".encode("utf-8")).hexdigest()
    cached = _CACHE.get(key)
    if cached:
        _CACHE.move_to_end(key)
        return cached

    if not _VOICE["ready"]:
        _ensure_voice()
        await asyncio.to_thread(_wait_voice_ready, 15.0)
    audio = await asyncio.to_thread(_synthesize_sync, text, speed)
    if not audio:
        return b""
    _CACHE[key] = audio
    while len(_CACHE) > CACHE_SIZE:
        _CACHE.popitem(last=False)
    return audio


# --- Tanitim sesi ----------------------------------------------------------

def intro_bytes() -> bytes:
    raw_path = (settings.intro_mp3 or "").strip().strip('"')
    if not raw_path:
        return b""
    path = Path(raw_path)
    try:
        stat = path.stat()
    except OSError:
        return b""
    key = f"{path}|{stat.st_mtime_ns}|{stat.st_size}"
    if _INTRO_CACHE["key"] == key:
        return _INTRO_CACHE["data"]
    try:
        data = path.read_bytes()
    except OSError as exc:
        log.warning("Tanitim sesi okunamadi (%s): %s", path, exc)
        return b""
    _INTRO_CACHE.update({"key": key, "data": data})
    log.info("Tanitim sesi yuklendi: %s (%.1f KB)", path.name, len(data) / 1024)
    return data


async def greeting_audio(text: str) -> bytes:
    """Telefon aramasi acilisi: tanitim klibi + dinamik TTS (varsa)."""
    intro = intro_bytes()
    speech = await synthesize(text)
    if intro and speech:
        return intro + speech
    return intro or speech
