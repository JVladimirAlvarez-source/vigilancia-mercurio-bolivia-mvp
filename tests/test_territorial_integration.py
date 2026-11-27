"""Geografía inmutable de SQLite y navegación Streamlit en T07."""

from uuid import uuid4

from app.app import CAPTURE, TERRITORIAL_VIEW, MODELS
from app.capture import SESSION
from app.inference_adapter import evaluate_case
from app.storage import CaseDraft, Storage
from app.territorial import aggregate_demand, read_current_records
from test_capture import click, open_case, run, screen
from test_nlp_integration import named


def _save(store, *, cid=None, version=None, patient=None, validated=True):
    values = {"fecha_notificacion": "2026-01-01", "edad": 17}
    return store.save_case(CaseDraft(case_id=cid, patient_id=patient, values=values,
                                     field_status=dict.fromkeys(values, "observed"),
                                     record_status="validated" if validated else "draft"), version)


def test_sqlite_version_geography_against_real_prediction(tmp_path):
    storage = Storage(tmp_path / "territory.db")
    storage.initialize_database()
    patient = str(uuid4())
    first = _save(storage, patient=patient)["case_id"]
    second = _save(storage, patient=patient)["case_id"]
    for cid in (first, second):
        storage.save_territorial_data(cid, 1, community_id="FIC-LOCAL", scope="community",
                                      source="levantamiento ficticio", latitude=-15.01, longitude=-65.01)
    stored, = storage.get_territorial_data(first, 1)
    assert stored["recorded_at"] and stored["accuracy_m"] is None
    evaluate_case(storage, first, 1, models_dir=MODELS)
    original, = aggregate_demand(*read_current_records(storage))
    assert original["notification_count"] == 2 and original["distinct_patients_known"] == 1
    assert original["evaluated_count"] == 1
    _save(storage, cid=first, version=1)
    assert storage.get_territorial_data(first, 2) == []
    assert storage.get_territorial_data(first, 1) == [stored]
    updated = aggregate_demand(*read_current_records(storage))
    assert sum(row["georeferenced"] * row["estimated_visits"] for row in updated) == 1
    assert sum(row["evaluated_count"] for row in updated) == 0


def _view(at, selection):
    at.radio(key="workspace_view").set_value(selection)
    return run(at)


def test_apptest_registration_recovery_demo_and_invalidation(tmp_path):
    path = tmp_path / "territory.db"
    at = screen(path)
    storage = Storage(path)
    cid = _save(storage)["case_id"]
    run(at)
    open_case(at, cid)
    assert at.session_state[SESSION].version == 1
    named(at, "text_input", "Identificador comunitario o institucional").set_value("FIC-PRIVADO")
    named(at, "text_input", "Fuente geográfica ficticia").set_value("levantamiento ficticio")
    named(at, "number_input", "Latitud WGS84").set_value(-15.0)
    named(at, "number_input", "Longitud WGS84").set_value(-65.0)
    named(at, "number_input", "Precisión (m)").set_value(120.0)
    click(at, "Guardar geografía")
    row, = storage.get_territorial_data(cid, 1)
    assert row["accuracy_m"] == 120 and row["community_id"] == "FIC-PRIVADO"
    fresh = _view(open_case(screen(path), cid), TERRITORIAL_VIEW)
    named(fresh, "radio", "Fuente territorial").set_value("local")
    run(fresh)
    click(fresh, "Calcular agrupaciones")
    assert named(fresh, "metric", "Notificaciones").value == "1"
    assert named(fresh, "metric", "Puntos aislados").value == "1"
    click(fresh, "Optimizar brigadas")
    assert named(fresh, "metric", "Demanda asignada").value == "1"
    assert any("al menos cinco" in item.value for item in fresh.info)

    named(fresh, "radio", "Fuente territorial").set_value("scenario")
    run(fresh)
    assert not any(b.label == "Optimizar brigadas" for b in fresh.button)
    click(fresh, "Calcular agrupaciones")
    assert named(fresh, "metric", "Agrupaciones").value == "2"
    click(fresh, "Optimizar brigadas")
    assert named(fresh, "metric", "Demanda asignada").value == "9"
    assert named(fresh, "metric", "Demanda no asignada con ubicación").value == "9"
    assert fresh.get("plotly_chart")
    assert fresh.get("download_button")[0].proto.label == "Descargar agregado territorial"
    named(fresh, "number_input", "Capacidad 1").set_value(6)
    run(fresh)
    assert not any(m.label == "Demanda asignada" for m in fresh.metric)
    named(fresh, "number_input", "Radio DBSCAN (km)").set_value(2.0)
    run(fresh)
    assert not any(m.label == "Agrupaciones" for m in fresh.metric)
    _view(fresh, CAPTURE)
    assert fresh.session_state[SESSION].case_id == cid
    click(fresh, "Crear nueva versión para corregir geografía")
    assert fresh.session_state[SESSION].version == 2
    assert storage.get_case(cid, 2)["record_status"] == "validated"
    assert storage.get_case(cid, 2)["values"] == storage.get_case(cid, 1)["values"]
    assert storage.get_territorial_data(cid, 1) == [row]
    assert storage.get_territorial_data(cid, 2) == []
