"""Comprobaciones WAV, Vosk real y WER sobre voces sintéticas locales."""

import io
import json
import os
from pathlib import Path
import re
import socket
import sys
import tempfile
import unicodedata
import wave

import pytest

from app import voice_engine as speech

ROOT = Path(__file__).resolve().parents[1]
CORPUS = json.loads((ROOT / "tests/fixtures/speech/corpus.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def speech_assets():
    model = Path(os.environ.get("VIGILANCIA_VOSK_MODEL_DIR", speech.DEFAULT_MODEL_DIR)).resolve()
    audio = Path(os.environ.get("VIGILANCIA_SPEECH_FIXTURES", ROOT / "data/local/qa/t05-audio")).resolve()
    if not model.is_dir() or any(not (audio / f"{row['id']}.wav").is_file() for row in CORPUS):
        reason = "Preparar el modelo Vosk local y los WAV ficticios según docs/DEPLOYMENT.md."
        if os.environ.get("T05_REQUIRE_ASSETS") == "1":
            pytest.fail(reason)
        pytest.skip(reason)
    return model, audio


def wav(samples=b"\x00\x00\xff\x7f", *, channels=1, width=2, rate=16000):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as target:
        target.setparams((channels, width, rate, 0, "NONE", "not compressed"))
        target.writeframes(samples)
    return buffer.getvalue()


@pytest.mark.parametrize("content, expected", [
    (b"", "EMPTY_AUDIO"),
    (wav(b""), "EMPTY_AUDIO"),
    (wav(b"\x00\x00" * 16000), "SILENT_AUDIO"),
    (wav(b"\x80\x00" * 16000), "SILENT_AUDIO"),
    (b"OggS" + bytes(40), "INVALID_AUDIO"),
    (wav()[:-1], "INVALID_AUDIO"),
    (wav() + b"x", "INVALID_AUDIO"),
    (wav(width=1), "INVALID_AUDIO"),
    (wav(channels=3, samples=bytes(12)), "INVALID_AUDIO"),
    (wav(rate=96000), "INVALID_AUDIO"),
    (wav(rate=4000), "INVALID_AUDIO"),
    (wav()[:20] + b"\x03" + wav()[21:], "INVALID_AUDIO"),
    (wav()[:28] + b"\x00\x00\x00\x00" + wav()[32:], "INVALID_AUDIO"),
])
def test_format_empty_or_silence(content, expected, tmp_path):
    result = speech.transcribe_audio(content, tmp_path / "no_model")
    assert (result["status"], result["error_code"], result["text"], result["segments"]) == (
        "error", expected, "", [],
    )


def test_limits_model_missing_and_no_files(tmp_path):
    missing = tmp_path / "missing"
    long_samples = b"\x00\x00" * (16000 * 60) + b"\xff\x7f"
    assert speech.transcribe_audio(wav(long_samples), missing)["error_code"] == "AUDIO_TOO_LONG"
    assert speech.transcribe_audio(bytes(speech.MAX_BYTES + 1), missing)["error_code"] == "AUDIO_TOO_LARGE"
    assert speech.transcribe_audio(wav(long_samples[:-2]), missing)["error_code"] == "SILENT_AUDIO"
    result = speech.transcribe_audio(wav(), missing)
    assert result["error_code"] == "MODEL_MISSING"
    assert result["duration_seconds"] == 2 / 16000
    assert not list(tmp_path.iterdir())


def test_missing_dependency_has_typed_error(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "vosk", None)
    assert speech.transcribe_audio(wav(), tmp_path)["error_code"] == "DEPENDENCY_MISSING"


def test_vosk_real_from_cold_load_without_python_network_or_temp_files(speech_assets, tmp_path, monkeypatch):
    model, clips = speech_assets

    def denied(*args, **kwargs):
        pytest.fail("Intento de acceso a la red desde Python")

    for method in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, method, denied)
    monkeypatch.setattr(socket, "getaddrinfo", denied)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    speech._load_model.cache_clear()
    clip = (clips / "cantidad.wav").read_bytes()
    result = speech.transcribe_audio(clip, model)
    assert result["status"] == "ok" and result["model_version"]
    assert "pescado de río" in result["text"]
    assert all(0 <= s["start_seconds"] <= s["end_seconds"] <= result["duration_seconds"] + 0.01
               for s in result["segments"])
    invalid_model = tmp_path / "invalid-model"
    invalid_model.mkdir()
    assert speech.transcribe_audio(clip, invalid_model)["error_code"] == "MODEL_INVALID"
    assert not list(invalid_model.iterdir())
    assert list(tmp_path.iterdir()) == [invalid_model]


def test_vosk_real_normalizes_stereo_and_48khz(speech_assets):
    import numpy as np

    model, clips = speech_assets
    with wave.open(str(clips / "cantidad.wav"), "rb") as source:
        mono = np.frombuffer(source.readframes(source.getnframes()), dtype="<i2")
    stereo = np.repeat(mono, 6).astype("<i2").tobytes()
    result = speech.transcribe_audio(wav(stereo, channels=2, rate=48000), model)
    assert result["status"] == "ok"
    assert "pescado" in result["text"]
    assert result["warnings"] == ["DOWNMIXED_TO_MONO", "RESAMPLED_TO_16000"]
    assert result["duration_seconds"] == len(mono) / 16000


def _words(text):
    return re.findall(r"\w+", unicodedata.normalize("NFC", text.casefold()))


def _word_errors(reference, hypothesis):
    ref, hyp = _words(reference), _words(hypothesis)
    costs = [[0] * (len(hyp) + 1) for _ in range(len(ref) + 1)]
    for i in range(len(ref) + 1):
        costs[i][0] = i
    for j in range(len(hyp) + 1):
        costs[0][j] = j
    for i, word in enumerate(ref, 1):
        for j, recognized in enumerate(hyp, 1):
            costs[i][j] = min(costs[i - 1][j - 1] + int(word != recognized),
                              costs[i - 1][j] + 1, costs[i][j - 1] + 1)
    substitutions = deletions = insertions = 0
    i, j = len(ref), len(hyp)
    while i or j:
        if i and j and costs[i][j] == costs[i - 1][j - 1] + int(ref[i - 1] != hyp[j - 1]):
            substitutions += int(ref[i - 1] != hyp[j - 1])
            i, j = i - 1, j - 1
        elif i and costs[i][j] == costs[i - 1][j] + 1:
            deletions += 1
            i -= 1
        else:
            insertions += 1
            j -= 1
    return {"S": substitutions, "D": deletions, "I": insertions, "N": len(ref), "errors": costs[-1][-1]}


def test_wer_counts():
    assert _word_errors("uno dos tres", "uno cuatro tres") == {
        "S": 1, "D": 0, "I": 0, "N": 3, "errors": 1,
    }
    assert _word_errors("uno dos", "uno tres dos")["I"] == 1
    assert _word_errors("Paciente de 8 meses", "")["D"] == 4


def test_real_vosk_functional_wer(speech_assets):
    model, clips = speech_assets
    results = []
    for row in CORPUS:
        result = speech.transcribe_audio((clips / f"{row['id']}.wav").read_bytes(), model)
        assert result["status"] == "ok"
        scores = _word_errors(row["reference"], result["text"])
        results.append(row | scores | {"recognized": result["text"], "WER": scores["errors"] / scores["N"]})
    total = {k: sum(row[k] for row in results) for k in ("S", "D", "I", "N", "errors")}
    if output := os.environ.get("T05_METRICS_PATH"):
        report = {"method": "synthetic_speech_functional", "samples": results,
                  "total": total | {"WER": total["errors"] / total["N"]}}
        Path(output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    assert total["N"] == 26
    assert total["errors"] == total["S"] + total["D"] + total["I"]
