"""AppTest con audio real de eSpeak, Vosk y el extractor de T04."""

import json
import sqlite3

from app.app import MODELS
from app.capture import SESSION
from app.exporter import export_record
from app.inference_adapter import evaluate_case
from app.storage import Storage
from test_capture import click, open_case, run, screen
from test_nlp_integration import decide, named, observed
from test_speech import speech_assets, wav

COUGH = "clin_64_tos"
NAUSEA = "clin_35_nauseas"


def origin(at, selected):
    named(at, "radio", "Origen del texto").set_value(selected)
    return run(at)


def upload(at, content):
    named(at, "radio", "Entrada de audio").set_value("Archivo WAV")
    run(at)
    at.file_uploader[0].set_value(("ficticio.wav", content, "audio/wav"))
    return run(at)


def test_real_voice_edit_review_save_and_recover(tmp_path, speech_assets, monkeypatch, caplog):
    model, clips = speech_assets
    monkeypatch.setenv("VIGILANCIA_VOSK_MODEL_DIR", str(model))
    database = tmp_path / "voice.db"
    store = Storage(database)
    at = origin(screen(database), "Voz")
    assert at.audio_input[0].sample_rate == 16000
    audio = (clips / "negacion.wav").read_bytes()
    at.audio_input[0].set_value(("ficticio.wav", audio, "audio/wav"))
    run(at)
    assert at.session_state[SESSION].nlp_batch is None
    click(at, "Transcribir audio")
    original = named(at, "text_area", "Transcripción para revisar").value
    assert original and at.audio_input[0].value is None
    assert at.session_state[SESSION].nlp_batch is None and not store.list_cases()
    edited = "MARCADOR VOZ FICTICIA 05Y. Niega tos. Presenta náuseas."
    named(at, "text_area", "Transcripción para revisar").set_value(edited)
    click(at, "Confirmar transcripción")
    click(at, "Extraer propuestas")
    proposals = at.session_state[SESSION].nlp_batch[-1]
    assert [(p["field_id"], p["proposed_value"], p["source"]) for p in proposals] == [
        (COUGH, 0, "nlp_voice"), (NAUSEA, 1, "nlp_voice"),
    ]
    assert observed(at, COUGH) == "not_recorded"
    assert not store.list_cases()
    decide(at, COUGH, "accept")
    decide(at, NAUSEA, "reject")
    click(at, "Aplicar revisión al formulario")
    assert observed(at, COUGH) == "no" and observed(at, NAUSEA) == "not_recorded"
    assert not store.list_cases()
    click(at, "Guardar borrador")
    cid = at.session_state[SESSION].case_id
    row = store.get_case(cid, include_private=True)
    assert row["values"] == {COUGH: 0}
    assert row["field_provenance"][COUGH]["source"] == "nlp_voice"
    assert row["field_provenance"][COUGH]["review_status"] == "accepted"

    fresh = open_case(screen(database), cid)
    assert observed(fresh, COUGH) == "no"
    origin(fresh, "Voz")
    assert not any(widget.label == "Transcripción para revisar" for widget in fresh.text_area)
    prediction = evaluate_case(store, cid, 1, models_dir=MODELS)
    with sqlite3.connect(database) as connection:
        dump = "\n".join(connection.iterdump())
    outputs = [
        json.dumps(row, ensure_ascii=False), json.dumps(prediction["input_snapshot"]), dump, caplog.text,
        *(export_record(store, cid, 1, format=fmt, prediction_id=prediction["prediction_id"])
          .content.decode("utf-8") for fmt in ("csv", "json")),
    ]
    assert all(not any(marker in value for marker in ("05Y", original, "Niega tos", "span_start", "RIFF", "ficticio.wav"))
               for value in outputs)


def test_wav_failure_removes_upload_and_keeps_text_and_manual(tmp_path, monkeypatch):
    monkeypatch.setenv("VIGILANCIA_VOSK_MODEL_DIR", str(tmp_path / "model-missing"))
    path = tmp_path / "fallback.db"
    at = origin(screen(path), "Voz")
    upload(at, b"not a wav")
    click(at, "Transcribir audio")
    assert any("WAV PCM" in w.value for w in at.warning)
    assert at.file_uploader[0].value is None
    at.file_uploader[0].set_value(("ficticio.wav", wav(), "audio/wav"))
    run(at)
    click(at, "Transcribir audio")
    assert any("Falta el modelo" in w.value for w in at.warning)
    assert not Storage(path).list_cases()
    origin(at, "Texto")
    named(at, "text_area", "Texto para revisar").set_value("Niega tos.")
    click(at, "Extraer propuestas")
    decide(at, COUGH, "accept")
    click(at, "Aplicar revisión al formulario")
    named(at, "selectbox", "Náuseas").set_value("yes")
    click(at, "Guardar borrador")
    result = Storage(path).get_case(at.session_state[SESSION].case_id)
    assert result["field_provenance"][COUGH]["source"] == "nlp_text"
    assert result["field_provenance"][NAUSEA]["source"] == "manual"


def test_wav_discard_clears_transcript_and_pending_extraction(tmp_path, speech_assets, monkeypatch):
    model, clips = speech_assets
    monkeypatch.setenv("VIGILANCIA_VOSK_MODEL_DIR", str(model))
    at = origin(screen(tmp_path / "discard.db"), "Voz")
    upload(at, (clips / "cantidad.wav").read_bytes())
    click(at, "Transcribir audio")
    assert "pescado de río" in named(at, "text_area", "Transcripción para revisar").value
    click(at, "Confirmar transcripción")
    click(at, "Extraer propuestas")
    assert at.session_state[SESSION].nlp_batch
    click(at, "Descartar audio y transcripción")
    assert at.session_state[SESSION].nlp_batch is None
    assert at.file_uploader[0].value is None
    assert not any(widget.label == "Transcripción para revisar" for widget in at.text_area)
    assert named(at, "button", "Extraer propuestas").disabled
