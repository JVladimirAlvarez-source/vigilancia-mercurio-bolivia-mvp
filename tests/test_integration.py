"""Integración T06 con modelos congelados y almacenamiento temporal."""

from datetime import UTC, datetime, timedelta
import hashlib
import json
import shutil

import numpy as np
import pytest
from streamlit.testing.v1 import AppTest

from app import app
from app.capture import SESSION
from app.capture_contract import LabResult, LabSample
from app.inference_adapter import EvaluationError, OUTCOMES, audit_shap, evaluate_case
from app.storage import CaseDraft, ReferenceError, Storage, ValidationError, WriteError, snapshot_sha256
from src.contracts import PRELAB
from src.features_pipeline import transform_record
from src.inference import predict_patient


@pytest.fixture
def store(tmp_path):
    storage = Storage(tmp_path / "t06.db")
    storage.initialize_database()
    return storage


def saved_case(store, values=None, **kwargs):
    values = values or {}
    return store.save_case(CaseDraft(values=values, field_status=dict.fromkeys(values, "observed"), **kwargs), None)


def _record(row):
    source = row["input_snapshot"]
    return source["model"] | source["normative"] | source.get("laboratory", {})


def _eval(store, case, **kwargs):
    return evaluate_case(store, case["case_id"], case["version"], models_dir=app.MODELS, **kwargs)


def test_pretrained_parity_explicit_historical_version_and_shap(store, artifacts):
    case = saved_case(store, {"edad": 28, "sexo": "F", "antecedente_exposicion_hg": 1,
                              "manifestacion_clinica_compatible": 1, "observaciones": "FICTICIO_PII",
                              "ocupacion": "FICTICIO_INEDITO", "fecha_notificacion": "2026-07-17"})
    cid = case["case_id"]
    store.save_case(CaseDraft(case_id=cid, values={"edad": 70}, field_status={"edad": "observed"}), 1)
    cutoff = datetime.now(UTC)
    row = _eval(store, case, cutoff=cutoff)
    same_action = _eval(store, case, cutoff=cutoff)
    stored = Storage(store.path).get_prediction(row["prediction_id"])
    assert same_action == stored == row
    assert len(store.list_predictions(cid, 1)) == 1
    assert not store.list_predictions(cid, 2)
    assert row["case_version"] == 1
    snapshot = row["input_snapshot"]
    assert set(snapshot) == {"model", "normative"} and snapshot["model"]["edad"] == 28
    assert "ocupacion" not in snapshot["model"]
    assert set(PRELAB) - snapshot["model"].keys() == {"ocupacion"}
    assert row["input_sha256"] == snapshot_sha256(snapshot)
    assert row["manifest_sha256"] == hashlib.sha256((app.MODELS / "manifest.json").read_bytes()).hexdigest()
    assert not any(term in json.dumps(snapshot) for term in ("FICTICIO", "row_id", "y_mehg_", "AX_late"))
    with pytest.raises(EvaluationError):
        evaluate_case(store, cid, None, models_dir=app.MODELS)
    with pytest.raises(ReferenceError):
        evaluate_case(store, cid, 19, models_dir=app.MODELS)

    raw = predict_patient(_record(row), artifacts)
    assert {k: row["result"][k] for k in raw} == raw
    assert raw["normativo"]["caso"]["clasificacion"] == "Probable"
    assert set(raw["m1"]) == set(OUTCOMES)
    assert {k: v["umbral"] for k, v in raw["m1"].items()} == artifacts["thresholds"]
    audit = row["result"]["trazabilidad_t06"]["shap"]
    assert len(audit) == 5
    for key, report in audit.items():
        assert report["verificada"] and report["clase"] == 1 and report["escala"] == "log_odds"
        assert report["forma"] == [1, len(artifacts["m1"][key].feature_name_)]
        assert report["residuo_aditividad"] < 1e-6
        assert {entry["campo"] for entry in raw["m1"][key]["factores_modelo_independiente"]} <= set(
            artifacts["m1"][key].feature_name_
        )
    first = next(iter(raw["m1"].values()))
    first["factores_modelo_independiente"][0]["contribucion_log_odds"] *= -1
    target = next(iter(raw["m1"]))
    assert not audit_shap(_record(row), artifacts, raw["m1"])[target]["verificada"]


def test_cutoff_rejects_late_version_panel_and_recorded_fact(store):
    now = datetime.now(UTC)
    cid = saved_case(store, {"edad": 22}, field_provenance={
        "edad": {"source": "manual", "recorded_at": (now + timedelta(minutes=1)).isoformat()},
    })
    with pytest.raises(EvaluationError, match="versión de ficha es posterior"):
        _eval(store, cid, cutoff=now)
    with pytest.raises(EvaluationError, match="posterior al corte en edad"):
        _eval(store, cid)
    case = saved_case(store)
    cutoff = datetime.now(UTC)
    panel = store.save_lab_panel(case["case_id"], 1, [], provenance={})
    with pytest.raises(EvaluationError, match="panel es posterior"):
        _eval(store, case, panel_id=panel, cutoff=cutoff)
    assert not store.list_predictions(case["case_id"], 1)


def test_lab_eligibility_zero_and_private_invariance(store, artifacts):
    values = {"edad": 28, "antecedente_exposicion_hg": 1, "manifestacion_clinica_compatible": 1}
    case = saved_case(store, values | {"observaciones": "MARCADOR_PRIVADO_1"})
    cid = case["case_id"]
    pre = _eval(store, case)
    assert not pre["result"]["m3b"]["elegible"]
    assert pre["result"]["m3b"]["puntaje"] is None
    assert pre["result"]["m3a"]["id"] == -1

    s1 = store.save_lab_sample(cid, 1, LabSample("cabello"), provenance={})
    r1 = store.save_lab_result(cid, 1, LabResult(s1, "Hg", 0, "ug/g", 1, "fixture"))
    s2 = store.save_lab_sample(cid, 1, LabSample("orina"), provenance={})
    r2 = store.save_lab_result(cid, 1, LabResult(s2, "Hg", 80, "ug/g", 1, "fixture"))
    with pytest.raises(ValidationError, match="incompatible_lab_unit"):
        store.save_lab_panel(cid, 1, [("lab_hg_orina_ug_g_cr", r2)], provenance={})
    s3 = store.save_lab_sample(cid, 1, LabSample("sangre"), provenance={})
    r3 = store.save_lab_result(cid, 1, LabResult(s3, "Hg", 25, "ug/L", 1, "fixture"))
    panel = store.save_lab_panel(cid, 1, [("lab_hg_cabello_ug_g", r1), ("lab_hg_orina_ug_g", r2),
                                         ("lab_hg_sangre_ug_l", r3)], provenance={})
    lab = _eval(store, case, panel_id=panel)
    assert lab["panel_id"] == panel and lab["input_snapshot"]["laboratory"]["lab_hg_cabello_ug_g"] == 0
    assert lab["result"]["m3b"]["elegible"] and np.isfinite(lab["result"]["m3b"]["puntaje"])
    assert lab["result"]["normativo"]["caso"]["clasificacion"] == "Confirmado"
    assert lab["result"]["m1"] == pre["result"]["m1"]
    old_features = transform_record(_record(pre), artifacts["transformers"])["m1"]
    new_features = transform_record(_record(lab), artifacts["transformers"])["m1"]
    np.testing.assert_equal(old_features, new_features)

    updated = values | {"observaciones": "MARCADOR_PRIVADO_2"}
    latest = store.save_case(CaseDraft(case_id=cid, values=updated,
                                       field_status=dict.fromkeys(updated, "observed")), 1)
    with pytest.raises(EvaluationError, match="otro caso o versión"):
        _eval(store, latest, panel_id=panel)
    new = _eval(store, latest)
    assert new["input_sha256"] == pre["input_sha256"]
    assert new["result"]["m1"] == pre["result"]["m1"]
    assert store.get_prediction(pre["prediction_id"]) == pre


def test_immutable_store_failure_and_corrupt_artifact(store, tmp_path, monkeypatch):
    case = saved_case(store)
    copied = tmp_path / "models"
    shutil.copytree(app.MODELS, copied)
    with (copied / "m1/thresholds.json").open("ab") as file:
        file.write(b" ")
    with pytest.raises(ValueError, match="Artefacto incongruente"):
        evaluate_case(store, case["case_id"], 1, models_dir=copied)
    with pytest.raises(FileNotFoundError):
        evaluate_case(store, case["case_id"], 1, models_dir=tmp_path / "missing")
    with monkeypatch.context() as scoped:
        def fail(*args, **kwargs):
            raise WriteError("database_busy")
        scoped.setattr(Storage, "save_prediction", fail)
        with pytest.raises(WriteError, match="database_busy"):
            _eval(store, case)
    assert not store.list_predictions(case["case_id"], 1)


def _entry(db):
    from app.app import main
    main(database=db)


def _button(at, label):
    next(widget for widget in at.button if widget.label == label).click()
    at.run(timeout=45)
    assert not at.exception


def _choose(at, label, value):
    next(widget for widget in at.selectbox if widget.label == label).set_value(value)
    at.run(timeout=45)
    assert not at.exception


def test_apptest_persists_once_and_recovers_without_model_engine(tmp_path):
    path = str(tmp_path / "ui.db")
    ui = AppTest.from_function(_entry, args=(path,)).run(timeout=45)
    _button(ui, "Guardar borrador")
    cid = ui.session_state[SESSION].case_id
    storage = Storage(path)
    assert not storage.list_predictions(cid, 1)
    _choose(ui, "Versión persistida para evaluar o exportar", 1)
    _button(ui, "Evaluar versión guardada")
    assert any("Evaluación persistida" in item.value for item in ui.success)
    prediction_id = storage.list_predictions(cid, 1)[0]["prediction_id"]
    ui.run(timeout=45)
    assert not ui.exception and len(storage.list_predictions(cid, 1)) == 1
    assert ui.get("download_button")
    fresh = AppTest.from_function(_entry, args=(path,)).run(timeout=45)
    _choose(fresh, "Caso local", cid)
    _button(fresh, "Abrir edición")
    _choose(fresh, "Versión persistida para evaluar o exportar", 1)
    _choose(fresh, "Consultar evaluación histórica", prediction_id)
    assert any("Corte de los datos registrados" in item.value for item in fresh.info)
    assert len(storage.list_predictions(cid, 1)) == 1


def test_local_evaluation_and_export_with_network_blocked(store, monkeypatch):
    import socket

    from app.exporter import export_record

    case = saved_case(store, {"edad": 30, "antecedente_exposicion_hg": 1})

    def denied(*args, **kwargs):
        pytest.fail("La evaluación o la exportación intentó acceder a la red.")

    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket.socket, "connect_ex", denied)
    monkeypatch.setattr(socket, "getaddrinfo", denied)
    prediction = _eval(store, case)
    assert prediction["result"]["normativo"]["caso"]["clasificacion"] == "Sospechoso"
    assert export_record(store, case["case_id"], 1, format="json",
                         prediction_id=prediction["prediction_id"]).content
