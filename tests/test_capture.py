"""Flujos T03 con AppTest y SQLite temporal."""

from datetime import date
import os
from pathlib import Path
import subprocess
import sys

from streamlit.testing.v1 import AppTest

from app.capture import SESSION, WARNING
from app.capture_contract import GROUP_MEMBERS, OPERATIONAL_FIELDS, RAW_FIELDS, project_prelab
from app.storage import CaseDraft, Storage, WriteError
from src.contracts import CLINICAL


def entry(database, use_vocabularies=False):
    from pathlib import Path

    import streamlit as st
    from app.app import main

    if use_vocabularies and "capture_vocabularies" not in st.session_state:
        st.session_state["capture_vocabularies"] = True
    main(data_dir=Path(database).parent, database=Path(database))


def screen(path, *, vocabulary=False):
    return run(AppTest.from_function(entry, args=(str(path), vocabulary)))


def run(at):
    at.run(timeout=35)
    assert not at.exception
    return at


def click(at, label):
    next(button for button in at.button if button.label == label).click()
    return run(at)


def control(at, kind, suffix):
    return next(widget for widget in getattr(at, kind) if widget.key and widget.key.endswith(":" + suffix))


def open_case(at, cid):
    at.selectbox(key="capture-target").set_value(cid)
    run(at)
    return click(at, "Abrir edición")


def test_entrypoint_from_streamlit_file(tmp_path, monkeypatch):
    database = tmp_path / "entrypoint.db"
    monkeypatch.setenv("VIGILANCIA_DB", str(database))
    root = Path(__file__).resolve().parents[1]
    at = run(AppTest.from_file(str(root / "app/app.py")))
    assert any(item.value == WARNING for item in at.warning)
    assert database.is_file()


def test_ui_renders_all_contract_fields_and_edits_exactly_thirty_symptoms(tmp_path):
    path = tmp_path / "capture.db"
    at = screen(path)
    assert any(item.value == WARNING for item in at.warning)
    owners = [
        widget.key.split(":value:", 1)[1]
        for kind in ("selectbox", "text_input", "text_area", "date_input", "number_input")
        for widget in getattr(at, kind) if widget.key and ":value:" in widget.key
    ]
    expected = {field["field_id"] for field in (*RAW_FIELDS, *OPERATIONAL_FIELDS)}
    expected.update(key for group in GROUP_MEMBERS.values() for key in group)
    expected.update(f["unit_field"] for f in OPERATIONAL_FIELDS if "unit_field" in f)
    assert len(owners) == len(set(owners)) == 114
    assert set(owners) == expected
    widgets = [control(at, "selectbox", f"value:{key}") for key in CLINICAL]
    assert len(widgets) == len({widget.key for widget in widgets}) == 30
    assert all(widget.value == "not_recorded" for widget in widgets)
    assert "clin_60_polineuropatia_periferica" in CLINICAL
    for index, widget in enumerate(widgets):
        widget.set_value("yes" if index % 2 else "no")
    click(at, "Guardar borrador")
    cid = at.session_state[SESSION].case_id
    stored = Storage(path).get_case(cid)
    assert {key: stored["values"][key] for key in CLINICAL} == {
        key: index % 2 for index, key in enumerate(CLINICAL)
    }
    assert next(item for item in at.button if item.label == "Guardar borrador").disabled


def test_missing_states_partial_dates_groups_age_and_recovery(tmp_path):
    path = tmp_path / "capture.db"
    at = screen(path)
    for key, value in zip(CLINICAL, ("no", "unknown", "not_evaluated", "not_applicable", "pending", "refused", "yes")):
        control(at, "selectbox", f"value:{key}").set_value(value)
    control(at, "number_input", "value:edad").set_value(6.0)
    control(at, "selectbox", "unit:edad").set_value("meses")
    control(at, "text_input", "value:fecha_exposicion").set_value("2026-07")
    control(at, "text_input", "value:via_exposicion").set_value("via_respiratoria")
    control(at, "selectbox", "value:via_respiratoria").set_value("yes")
    control(at, "text_input", "value:ci").set_value("000087")
    control(at, "number_input", "value:EXT_27b_quema_amalgama_frecuencia").set_value(4.0)
    control(at, "text_input", "unit:EXT_27b_quema_amalgama_frecuencia").set_value("eventos/semana")
    click(at, "Finalizar ficha")
    assert any("Campo obligatorio" in error.value for error in at.error)
    assert not Storage(path).list_cases()
    click(at, "Guardar borrador")
    cid = at.session_state[SESSION].case_id
    store = Storage(path)
    original = store.get_case(cid)
    assert original["values"]["fecha_exposicion"] == "2026-07"
    assert original["field_representations"]["edad"]["canonical_value"] == 0.5
    assert set(original["field_status"].values()) == {
        "observed", "unknown", "not_evaluated", "not_applicable", "pending", "refused",
    }
    assert control(at, "selectbox", f"value:{CLINICAL[7]}").value == "not_recorded"
    projection = project_prelab(original["values"], original["field_status"], vocabularies={})
    assert projection["model"]["via_respiratoria"] == 1 and projection["model"]["via_dermica"] is None
    assert projection["exclusions"]["EXT_27b_quema_amalgama_frecuencia"] == "burn_period_unknown"
    history_public = [df.value.to_string() for df in at.dataframe]
    assert all("000087" not in value for value in history_public)

    fresh = open_case(screen(path), cid)
    assert control(fresh, "text_input", "value:ci").value == "000087"
    assert control(fresh, "selectbox", "unit:edad").value == "meses"
    assert control(fresh, "selectbox", f"value:{CLINICAL[3]}").value == "not_applicable"
    control(fresh, "date_input", "value:fecha_notificacion").set_value(date(2026, 8, 15))
    run(fresh)
    click(fresh, "Finalizar ficha")
    assert store.get_case(cid)["record_status"] == "validated"
    assert store.get_case(cid, 1) == original
    assert [row["version"] for row in store.get_case_history(cid)] == [1, 2]


def test_canonical_category_and_unknown_original(tmp_path):
    path = tmp_path / "capture.db"
    at = screen(path, vocabulary=True)
    control(at, "selectbox", "mode:ocupacion").set_value("canónico")
    run(at)
    catalog = control(at, "selectbox", "catalog:ocupacion")
    assert "Minería" in catalog.options
    catalog.set_value("Mineria")
    control(at, "text_input", "value:ocupacion_momento_exposicion").set_value("  ocupación ficticia sin código  ")
    click(at, "Guardar borrador")
    values = Storage(path).get_case(at.session_state[SESSION].case_id)["values"]
    assert values["ocupacion"] == "Mineria"
    assert values["ocupacion_momento_exposicion"] == "  ocupación ficticia sin código  "


def test_conflict_write_failure_discard_and_case_isolation(tmp_path, monkeypatch):
    path = tmp_path / "capture.db"
    at = screen(path)
    click(at, "Guardar borrador")
    first = at.session_state[SESSION].case_id
    store = Storage(path)
    second = store.save_case(CaseDraft(values={"ci": "000002"}, field_status={"ci": "observed"}), None)["case_id"]
    control(at, "text_input", "value:ci").set_value("000001")
    run(at)
    with monkeypatch.context() as scoped:
        def unavailable(*args, **kwargs):
            raise WriteError("database_busy")

        scoped.setattr(Storage, "save_case", unavailable)
        click(at, "Guardar borrador")
        assert any("sin confirmar" in error.value for error in at.error)
    assert control(at, "text_input", "value:ci").value == "000001"
    store.save_case(CaseDraft(case_id=first), 1)
    click(at, "Guardar borrador")
    assert any("Conflicto de versión" in error.value for error in at.error)
    assert control(at, "text_input", "value:ci").value == "000001"
    open_case(at, second)
    assert at.session_state[SESSION].case_id == first
    assert any("confirme el descarte" in warning.value for warning in at.warning)
    next(box for box in at.checkbox if "Descartar edición" in box.label).check()
    click(at, "Abrir edición")
    assert at.session_state[SESSION].case_id == second
    assert control(at, "text_input", "value:ci").value == "000002"
    assert store.get_case(first)["version"] == 2


def test_manual_lab_persists_revisions_and_explicit_panel(tmp_path):
    path = tmp_path / "capture.db"
    at = screen(path)
    click(at, "Guardar borrador")
    cid = at.session_state[SESSION].case_id
    control(at, "selectbox", "lab:matrix").set_value("orina")
    run(at)
    click(at, "Guardar muestra")
    store = Storage(path)
    sample = store.get_lab_history(cid, 1)["lab_samples"][0]["sample_id"]

    def result(value, unit, supersedes=None):
        control(at, "selectbox", "lab:result_sample").set_value(sample)
        run(at)
        control(at, "text_input", "lab:analyte").set_value("Hg")
        control(at, "number_input", "lab:result_value").set_value(value)
        control(at, "text_input", "lab:result_unit").set_value(unit)
        if supersedes:
            control(at, "selectbox", "lab:result_correction").set_value(supersedes)
        click(at, "Guardar resultado")
        return store.get_lab_history(cid, 1)["lab_results"][-1]["result_id"]

    zero = result(0.0, "ug/g")
    corrected = result(1.5, "ug/g", zero)
    slot = "lab_hg_orina_ug_g"
    assert control(at, "selectbox", f"lab:panel:{slot}").value is None
    control(at, "selectbox", "lab:panel:lab_hg_orina_ug_g_cr").set_value(zero)
    run(at)
    click(at, "Guardar panel")
    assert any("incompatible_lab_unit" in error.value for error in at.error)
    assert not store.get_lab_history(cid, 1)["lab_panels"]
    control(at, "selectbox", "lab:panel:lab_hg_orina_ug_g_cr").set_value(None)
    control(at, "selectbox", f"lab:panel:{slot}").set_value(zero)
    run(at)
    click(at, "Guardar panel")
    history = store.get_lab_history(cid, 1)
    assert history["lab_panels"], [item.value for item in at.error]
    assert history["lab_results"][-1]["supersedes_result_id"] == zero
    assert history["lab_results"][-1]["result_id"] == corrected
    stored = store.get_lab_panel(history["lab_panels"][0]["panel_id"])
    assert stored["projection"][slot] == 0.0


def test_failed_integrity_visible_and_capture_works_without_cohort(tmp_path, monkeypatch):
    from app import app

    app.load_engine.clear()
    try:
        with monkeypatch.context() as scoped:
            scoped.setattr(app, "MODELS", tmp_path / "missing-models")
            at = screen(tmp_path / "no-model.db")
            assert not at.error
            at.radio(key="workspace_view").set_value(app.CLINICAL_VIEW)
            run(at)
            assert any("No se pudo cargar el backend congelado" in error.value for error in at.error)
            assert any(item.value == "Verificación SHA-256 fallida" for item in at.sidebar.error)
            assert not at.tabs
            at.radio(key="workspace_view").set_value(app.CAPTURE)
            run(at)
            click(at, "Guardar borrador")
            assert Storage(tmp_path / "no-model.db").list_cases()
    finally:
        app.load_engine.clear()


def test_app_test_restarts_in_independent_processes_with_network_denied(tmp_path):
    script = r"""
import socket
import sys
from pathlib import Path
from streamlit.testing.v1 import AppTest

def denied(*args, **kwargs):
    raise AssertionError("Intento de red")
socket.socket.connect = denied
socket.socket.connect_ex = denied
socket.getaddrinfo = denied
database, phase = sys.argv[1:]
app = AppTest.from_string(f"from app.app import main\nfrom pathlib import Path\nmain(Path({database!r}).parent, Path({database!r}))")
app.run(timeout=35)
assert not app.exception
if phase == "save":
    next(w for w in app.text_input if w.key and w.key.endswith(":value:ci")).set_value("000009")
    next(w for w in app.button if w.label == "Guardar borrador").click().run(timeout=35)
    assert any("Versión 1 guardada" in message.value for message in app.success)
else:
    from app.storage import Storage
    case = Storage(database).list_cases()[0]["case_id"]
    app.selectbox(key="capture-target").set_value(case)
    app.run(timeout=35)
    next(w for w in app.button if w.label == "Abrir edición").click().run(timeout=35)
    assert next(w for w in app.text_input if w.key and w.key.endswith(":value:ci")).value == "000009"
assert not app.exception
"""
    for phase in ("save", "recover"):
        subprocess.run([sys.executable, "-c", script, str(tmp_path / "restart.db"), phase],
                       cwd=Path(__file__).resolve().parents[1], check=True, timeout=50,
                       env=os.environ | {"PYTHONDONTWRITEBYTECODE": "1"})
