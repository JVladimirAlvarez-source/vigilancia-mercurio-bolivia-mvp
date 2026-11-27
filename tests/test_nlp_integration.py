"""Interacción real de Streamlit ante SQLite temporal y backend congelado."""

import json
import sqlite3

import pytest

from app.app import MODELS
from app.capture import SESSION
from app.exporter import export_record
from app.inference_adapter import evaluate_case
from app.storage import CaseDraft, Storage, WriteError
from test_capture import click, control, open_case, run, screen

NAUSEA = "clin_35_nauseas"
VOMIT = "clin_36_vomito"
COUGH = "clin_64_tos"
DYSPNEA = "clin_63_disnea"


def named(at, kind, text):
    return next(item for item in getattr(at, kind) if item.label == text)


def extract(at, text):
    named(at, "text_area", "Texto para revisar").set_value(text)
    return click(at, "Extraer propuestas")


def decide(at, field, action):
    editor = at.session_state[SESSION]
    proposal = next(item for item in editor.nlp_batch[-1] if item["field_id"] == field)
    control(at, "selectbox", f'{proposal["proposal_id"]}:action').set_value(action)
    run(at)
    return proposal["proposal_id"]


def observed(at, field):
    return control(at, "selectbox", f"value:{field}").value


def test_review_apply_then_explicit_save_recovery_and_privacy(tmp_path):
    path = tmp_path / "nlp.db"
    at = screen(path)
    store = Storage(path)
    control(at, "selectbox", f"value:{DYSPNEA}").set_value("yes")
    text = "MARCADOR FICTICIO 41X. Niega náuseas y vómito. Presenta tos. Posible ataxia."
    extract(at, text)
    assert any("Niega náuseas y vómito" in item.value for item in at.text)
    assert any("Negada" in item.value for item in at.caption)
    assert observed(at, DYSPNEA) == "yes" and observed(at, NAUSEA) == "not_recorded"
    assert not store.list_cases()
    decide(at, NAUSEA, "accept")
    decide(at, VOMIT, "reject")
    cough = decide(at, COUGH, "correct")
    control(at, "selectbox", f"{cough}:value").set_value(0)
    click(at, "Aplicar revisión al formulario")
    assert observed(at, NAUSEA) == "no"
    assert observed(at, COUGH) == "no"
    assert observed(at, VOMIT) == "not_recorded"
    assert observed(at, DYSPNEA) == "yes"
    assert [p["field_id"] for p in at.session_state[SESSION].nlp_batch[-1]] == ["clin_59_ataxia"]
    assert not store.list_cases()
    cid = at.session_state[SESSION].case_id

    with pytest.MonkeyPatch.context() as scoped:
        def failed(*args, **kwargs):
            raise WriteError("database_busy")

        scoped.setattr(Storage, "save_case", failed)
        click(at, "Guardar borrador")
        assert any("SQLite sin confirmar" in item.value for item in at.error)
        assert observed(at, NAUSEA) == "no"
    click(at, "Guardar borrador")
    row = store.get_case(cid, include_private=True)
    assert row["values"] == {NAUSEA: 0, COUGH: 0, DYSPNEA: 1}
    assert row["field_provenance"][NAUSEA]["review_status"] == "accepted"
    assert row["field_provenance"][DYSPNEA]["source"] == "manual"
    assert not store.list_predictions(cid, 1)

    fresh = open_case(screen(path), cid)
    assert observed(fresh, NAUSEA) == "no"
    assert named(fresh, "text_area", "Texto para revisar").value == ""
    assert not any("41X" in str(item.value) for item in fresh.text)
    prediction = evaluate_case(store, cid, 1, models_dir=MODELS)
    with sqlite3.connect(path) as connection:
        database_contents = "\n".join(connection.iterdump())
    output = [
        json.dumps(row, ensure_ascii=False), json.dumps(prediction["input_snapshot"], ensure_ascii=False),
        database_contents, *(export_record(store, cid, 1, format=fmt, prediction_id=prediction["prediction_id"])
                             .content.decode("utf-8") for fmt in ("json", "csv")),
    ]
    assert all("41X" not in value and "Niega náuseas" not in value and "span_start" not in value
               for value in output)


def test_confirmed_replace_version_race_and_switch_case(tmp_path):
    path = tmp_path / "conflict.db"
    at = screen(path)
    store = Storage(path)
    first = store.save_case(CaseDraft(values={NAUSEA: 1}, field_status={NAUSEA: "observed"}), None)["case_id"]
    second = store.save_case(CaseDraft(), None)["case_id"]
    run(at)
    open_case(at, first)
    extract(at, "Niega náuseas. ETIQUETA CASO UNO.")
    nausea = decide(at, NAUSEA, "accept")
    click(at, "Aplicar revisión al formulario")
    assert any("Confirme expresamente" in item.value for item in at.error)
    assert observed(at, NAUSEA) == "yes" and store.get_case(first)["version"] == 1
    control(at, "checkbox", f"{nausea}:replace").check()
    store.save_case(CaseDraft(case_id=first, values={NAUSEA: 1}, field_status={NAUSEA: "observed"}), 1)
    click(at, "Aplicar revisión al formulario")
    assert any("Conflicto de versión" in item.value for item in at.error)
    assert observed(at, NAUSEA) == "yes"
    assert store.get_case(first)["version"] == 2
    open_case(at, second)
    assert at.session_state[SESSION].nlp_batch is None
    assert not named(at, "text_area", "Texto para revisar").value
    assert not any("ETIQUETA CASO UNO" in str(item.value) for item in at.text)
    open_case(at, first)
    extract(at, "Niega náuseas.")
    nausea = decide(at, NAUSEA, "accept")
    control(at, "checkbox", f"{nausea}:replace").check()
    click(at, "Aplicar revisión al formulario")
    assert observed(at, NAUSEA) == "no" and store.get_case(first)["version"] == 2
    click(at, "Guardar borrador")
    assert store.get_case(first)["values"][NAUSEA] == 0
    assert store.get_case(first, 2)["values"][NAUSEA] == 1


def test_manual_fallback_when_spacy_unavailable(tmp_path, monkeypatch):
    from app import nlp_engine

    path = tmp_path / "manual.db"

    def unavailable():
        raise ImportError("sensitive sentinel")

    monkeypatch.setattr(nlp_engine, "_patterns", unavailable)
    at = extract(screen(path), "Presenta tos.")
    assert any("Asistente indisponible" in item.value for item in at.warning)
    control(at, "selectbox", f"value:{COUGH}").set_value("yes")
    click(at, "Guardar borrador")
    case = Storage(path).get_case(at.session_state[SESSION].case_id)
    assert case["values"][COUGH] == 1 and case["field_provenance"][COUGH]["source"] == "manual"


def test_infant_ui_and_review_with_network_blocked(tmp_path, monkeypatch):
    import socket

    def denied(*args, **kwargs):
        pytest.fail("El flujo local intentó conectarse a la red.")

    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket.socket, "connect_ex", denied)
    monkeypatch.setattr(socket, "getaddrinfo", denied)
    path = tmp_path / "infant.db"
    at = extract(screen(path), "Paciente de 8 meses. Posible ataxia.")
    decide(at, "edad", "correct")
    click(at, "Aplicar revisión al formulario")
    assert control(at, "number_input", "value:edad").value == 8
    assert control(at, "selectbox", "unit:edad").value == "meses"
    assert not Storage(path).list_cases()
    click(at, "Guardar borrador")
    row = Storage(path).get_case(at.session_state[SESSION].case_id, include_private=True)
    rep = row["field_representations"]["edad"]
    assert rep["original_value"] == 8 and rep["original_unit"] == "meses"
    assert rep["canonical_value"] == pytest.approx(8 / 12)
    assert row["private"]["field_representations"]["edad"]["provenance"] == "nlp_text"
