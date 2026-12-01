"""Validación WAV y reconocimiento local. Ninguna entrada se escribe a disco."""

from functools import lru_cache
import json
from math import gcd
from pathlib import Path
import re
from struct import unpack_from
from threading import Lock
from typing import Literal, TypedDict

import numpy as np

SAMPLE_RATE = 16000
MAX_BYTES = 5 * 1024 * 1024
MAX_SECONDS = 60
DEFAULT_MODEL_DIR = (
    Path(__file__).resolve().parents[1] / "data/local_assets/vosk-es/vosk-model-small-es-0.42"
)

ErrorCode = Literal[
    "INVALID_AUDIO", "AUDIO_TOO_LARGE", "AUDIO_TOO_LONG", "EMPTY_AUDIO", "SILENT_AUDIO",
    "DEPENDENCY_MISSING", "MODEL_MISSING", "MODEL_INVALID", "NO_SPEECH", "TRANSCRIPTION_FAILED",
]


class Segment(TypedDict):
    text: str
    start_seconds: float | None
    end_seconds: float | None


class Transcription(TypedDict):
    status: Literal["ok", "error"]
    text: str
    segments: list[Segment]
    duration_seconds: float | None
    model_version: str | None
    warnings: list[str]
    error_code: ErrorCode | None


class _SpeechError(ValueError):
    def __init__(self, code: ErrorCode):
        super().__init__(code)
        self.code = code


def _wav_chunks(wav_bytes):
    if len(wav_bytes) < 12 or wav_bytes[:4] != b"RIFF" or wav_bytes[8:12] != b"WAVE":
        raise _SpeechError("INVALID_AUDIO")
    if unpack_from("<I", wav_bytes, 4)[0] + 8 != len(wav_bytes):
        raise _SpeechError("INVALID_AUDIO")
    chunks = {}
    cursor = 12
    while cursor + 8 <= len(wav_bytes):
        tag, size = unpack_from("<4sI", wav_bytes, cursor)
        start = cursor + 8
        end = start + size
        cursor = end + (size % 2)
        if cursor > len(wav_bytes):
            raise _SpeechError("INVALID_AUDIO")
        if tag in {b"fmt ", b"data"}:
            if tag in chunks:
                raise _SpeechError("INVALID_AUDIO")
            chunks[tag] = memoryview(wav_bytes)[start:end]
    if cursor != len(wav_bytes) or chunks.keys() != {b"fmt ", b"data"}:
        raise _SpeechError("INVALID_AUDIO")
    return chunks[b"fmt "], chunks[b"data"]


def _validate_audio(wav_bytes):
    if not isinstance(wav_bytes, bytes):
        raise _SpeechError("INVALID_AUDIO")
    if not wav_bytes:
        raise _SpeechError("EMPTY_AUDIO")
    if len(wav_bytes) > MAX_BYTES:
        raise _SpeechError("AUDIO_TOO_LARGE")
    fmt, raw = _wav_chunks(wav_bytes)
    if len(fmt) < 16:
        raise _SpeechError("INVALID_AUDIO")
    encoding, channels, rate, byte_rate, alignment, width = unpack_from("<HHIIHH", fmt)
    if (encoding != 1 or channels not in (1, 2) or width != 16 or not 8000 <= rate <= 48000
            or alignment != channels * 2 or byte_rate != rate * alignment or len(raw) % alignment):
        raise _SpeechError("INVALID_AUDIO")
    frames = len(raw) // alignment
    if not frames:
        raise _SpeechError("EMPTY_AUDIO")
    if frames > rate * MAX_SECONDS:
        raise _SpeechError("AUDIO_TOO_LONG")
    return raw, rate, channels, frames / rate


def _normalize(raw, rate, channels):
    warnings = []
    samples = np.frombuffer(raw, dtype="<i2")
    if channels == 2:
        samples = samples.reshape(-1, 2).mean(axis=1)
        warnings.append("DOWNMIXED_TO_MONO")
    if np.ptp(samples.astype(np.int32)) < 16:
        raise _SpeechError("SILENT_AUDIO")
    if rate != SAMPLE_RATE:
        from scipy.signal import resample_poly

        factor = gcd(rate, SAMPLE_RATE)
        samples = resample_poly(samples.astype(np.float64), SAMPLE_RATE // factor, rate // factor)
        warnings.append("RESAMPLED_TO_16000")
    if warnings:
        samples = np.clip(np.rint(samples), -32768, 32767).astype("<i2")
    return samples.tobytes(), warnings


_MODEL_LOCK = Lock()


@lru_cache(maxsize=1)
def _load_model(model_dir):
    try:
        from vosk import KaldiRecognizer, Model, SetLogLevel
    except (ImportError, OSError):
        raise _SpeechError("DEPENDENCY_MISSING") from None
    SetLogLevel(-1)
    try:
        # model_path explícito evita la búsqueda y descarga implícitas por idioma.
        return Model(model_path=str(model_dir)), KaldiRecognizer
    except Exception:
        raise _SpeechError("MODEL_INVALID") from None


def _recognize(pcm, model_dir):
    if not model_dir.is_dir():
        raise _SpeechError("MODEL_MISSING")
    with _MODEL_LOCK:
        model, recognizer_type = _load_model(model_dir)
    recognizer = recognizer_type(model, SAMPLE_RATE)
    recognizer.SetWords(True)
    segments = []

    def add_segment(payload):
        result = json.loads(payload)
        text = result["text"].strip()
        if text:
            words = result.get("result") or []
            segments.append({
                "text": text,
                "start_seconds": words[0]["start"] if words else None,
                "end_seconds": words[-1]["end"] if words else None,
            })

    for start in range(0, len(pcm), 8000):
        if recognizer.AcceptWaveform(pcm[start:start + 8000]):
            add_segment(recognizer.Result())
    add_segment(recognizer.FinalResult())
    return segments


def transcribe_audio(wav_bytes: bytes, model_dir: str | Path) -> Transcription:
    """Devuelve segmentos y códigos sanitizados. El caché contiene solo el modelo."""
    result: Transcription = {
        "status": "error", "text": "", "segments": [], "duration_seconds": None,
        "model_version": None, "warnings": [], "error_code": None,
    }
    try:
        raw, rate, channels, result["duration_seconds"] = _validate_audio(wav_bytes)
        pcm, result["warnings"] = _normalize(raw, rate, channels)
        directory = Path(model_dir).expanduser().resolve()
        segments = _recognize(pcm, directory)
        if match := re.fullmatch(r"vosk-model-[a-z-]+-([0-9]+(?:\.[0-9]+)*)", directory.name):
            result["model_version"] = match[1]
        if not segments:
            raise _SpeechError("NO_SPEECH")
        result.update(status="ok", text=" ".join(s["text"] for s in segments), segments=segments)
    except _SpeechError as error:
        result["error_code"] = error.code
    except Exception:
        result["error_code"] = "TRANSCRIPTION_FAILED"
    return result
