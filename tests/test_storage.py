"""Pruebas de T02 con SQLite real y datos ficticios."""

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from threading import Barrier
from uuid import UUID, uuid4

import pytest

from app.capture_contract import LabResult, LabSample, OriginalRepresentation, project_prelab
from app.storage import (
    DEFAULT_DATABASE,
    LAB_FIELDS,
    ROOT,
    TABLES,
    BackupError,
    CaseDraft,
    ReferenceError,
    SchemaError,
    Storage,
    ValidationError,
    VersionConflict,
    WriteError,
    snapshot_sha256,
)


@pytest.fixture
def store(tmp_path):
    storage = Storage(tmp_path / "cases.db")
    storage.initialize_database()
    return storage


def _case(store, **overrides):
    values = {"fecha_notificacion": "2026-07-15", "edad": 27} | overrides
    return store.save_case(CaseDraft(values=values, field_status=dict.fromkeys(values, "observed")), None)


def _audit(path):
    with closing(sqlite3.connect(path)) as connection:
        return connection.execute("SELECT action, metadata_json FROM audit_log ORDER BY rowid").fetchall()


def test_initialization_exact_tables_and_pragmas_per_connection(tmp_path):
    expected = {
        "patients_private", "cases", "case_versions", "case_private", "lab_panels", "lab_samples",
        "lab_results", "predictions", "territorial_data", "audit_log",
    }
    storage = Storage(tmp_path / "settings.db", wal=True, busy_timeout_ms=2345)
    storage.initialize_database()
    storage.initialize_database()
    assert TABLES == expected
    assert DEFAULT_DATABASE == ROOT / "data/local/vigilancia.db"
    for _ in range(2):
        with storage._transaction() as connection:
            assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
            assert connection.execute("PRAGMA busy_timeout").fetchone()[0] == 2345
            assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
            assert connection.execute("PRAGMA user_version").fetchone()[0] == 1
            assert {row[0] for row in connection.execute("SELECT name FROM sqlite_schema WHERE type='table'")} == expected
            assert connection.execute("PRAGMA index_list('predictions')").fetchall()
        with pytest.raises(sqlite3.ProgrammingError):
            connection.execute("SELECT 1")
    storage.check_integrity()


@pytest.mark.parametrize("version", (0, 99))
def test_unknown_schema_is_rejected_without_migrating(tmp_path, version):
    db = tmp_path / "unknown.db"
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute("CREATE TABLE existing (value TEXT)")
        connection.execute("INSERT INTO existing VALUES ('keep')")
        connection.execute(f"PRAGMA user_version = {version}")
    before = db.read_bytes()
    with pytest.raises(SchemaError, match="unsupported_schema"):
        Storage(db).initialize_database()
    assert db.read_bytes() == before


def test_reconnect_and_new_process_without_network_or_model_imports(store):
    value = _case(store)
    assert UUID(value["case_id"]).version == 4
    assert datetime.fromisoformat(value["updated_at"]).utcoffset().total_seconds() == 0
    script = """
import importlib.abc
import socket
import sys

class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, name, *args):
        if name.split(".")[0] in {"lightgbm", "sklearn", "joblib", "pandas", "shap", "hdbscan", "streamlit"}:
            raise AssertionError(f"unexpected import: {name}")
def forbidden(*args, **kwargs):
    raise AssertionError("unexpected network access")
socket.socket.connect = forbidden
socket.socket.connect_ex = forbidden
sys.meta_path.insert(0, Guard())

from app.storage import CaseDraft, Storage
storage = Storage(sys.argv[1])
current = storage.get_case(sys.argv[2])
assert current["version"] == 1 and current["values"]["edad"] == 27
storage.save_case(CaseDraft(case_id=current["case_id"]), current["version"])
storage.check_integrity()
"""
    subprocess.run([sys.executable, "-c", script, str(store.path), value["case_id"]], cwd=ROOT,
                   env=os.environ | {"PYTHONDONTWRITEBYTECODE": "1"}, check=True, timeout=20)
    assert Storage(store.path).get_case(value["case_id"])["version"] == 2
    assert Storage(store.path).get_case(value["case_id"], 1)["values"]["edad"] == 27


def test_draft_finalization_privacy_and_representations_round_trip(store):
    private_marker = "FICTICIO_RESTRINGIDO"
    original = {
        "fecha_exposicion": "2026-07", "edad": 6, "ocupacion": "categoría ficticia sin código",
        "clin_35_nauseas": 0, "clin_36_vomito": None, "clin_37_disfagia": None,
        "ci": "000001", "telefono": "000002", "nombre_apellido": private_marker,
        "cargo_notificador": private_marker, "observaciones": private_marker,
    }
    statuses = dict.fromkeys(original, "observed") | {
        "clin_36_vomito": "not_applicable", "clin_37_disfagia": "not_evaluated",
    }
    draft = CaseDraft(values=original, field_status=statuses, field_provenance={
        "edad": {"source": "manual", "evidence": private_marker, "recorded_at": "2026-07-15T12:00:00+00:00"},
        "ci": {"source": "manual", "evidence": private_marker},
    }, field_representations={
        "edad": OriginalRepresentation(6, "meses", private_marker),
    }, private={"transcripcion": private_marker, "evidencia_nlp": [{"text": private_marker}]})
    saved = store.save_case(draft, None)
    case_id = saved["case_id"]
    plain = store.get_case(case_id)
    assert plain["schema_version"] == "0.2.0"
    assert plain["values"]["fecha_exposicion"] == "2026-07"
    assert plain["values"]["ocupacion"] == original["ocupacion"]
    assert plain["values"]["clin_35_nauseas"] == 0 and plain["values"]["clin_36_vomito"] is None
    assert plain["field_status"]["clin_36_vomito"] == "not_applicable"
    assert plain["field_status"]["clin_37_disfagia"] == "not_evaluated"
    assert plain["field_representations"]["edad"]["canonical_value"] == 0.5
    assert plain["field_representations"]["edad"]["original_value"] == 6
    assert plain["field_provenance"]["edad"]["source"] == "manual"
    assert plain["field_provenance"]["edad"]["recorded_at"].endswith("+00:00")
    restricted = Storage(store.path).get_case(case_id, include_private=True)
    assert restricted["identity"]["ci"] == "000001" and restricted["identity"]["telefono"] == "000002"
    assert restricted["private"]["values"]["cargo_notificador"] == private_marker
    assert restricted["private"]["field_provenance"]["edad"]["evidence"] == private_marker
    assert restricted["private"]["field_status"]["ci"] == "observed"
    assert restricted["private"]["field_representations"]["edad"]["provenance"] == private_marker
    serialized = json.dumps([plain, store.list_cases(), store.get_case_history(case_id), _audit(store.path)])
    for marker in (private_marker, "cargo_notificador", "000001", "000002", "transcripcion", "evidencia_nlp"):
        assert marker not in serialized

    with pytest.raises(ValidationError) as error:
        store.save_case(replace(draft, case_id=case_id, record_status="validated"), 1)
    assert error.value.fields == {"fecha_notificacion": "required_to_finalize"}
    assert store.get_case(case_id) == plain
    validated = replace(draft, case_id=case_id, record_status="validated",
                        values=original | {"fecha_notificacion": "2026-07-15"},
                        field_status=statuses | {"fecha_notificacion": "observed"})
    assert store.save_case(validated, 1)["record_status"] == "validated"
    assert store.get_case(case_id, 1) == plain
    assert len(store.list_cases()) == 1 and store.list_cases()[0]["version"] == 2


def test_out_of_model_range_kept_in_draft_but_rejected_on_finalization(store):
    first = _case(store, edad=140)
    assert store.get_case(first["case_id"])["values"]["edad"] == 140
    draft = CaseDraft(case_id=first["case_id"], values={"edad": 140, "fecha_notificacion": "2026-07-15"},
                      field_status={"edad": "observed", "fecha_notificacion": "observed"}, record_status="validated")
    with pytest.raises(ValidationError) as error:
        store.save_case(draft, 1)
    assert error.value.fields == {"edad": "backend_validation"}


@pytest.mark.parametrize("number", (float("nan"), float("inf"), float("-inf")))
def test_rejects_nonfinite_json_and_geo_without_side_effects(store, number):
    with pytest.raises(ValidationError, match="invalid_json"):
        store.save_case(CaseDraft(private={"evidencia_nlp": {"value": number}}), None)
    assert not store.list_cases()
    case = _case(store)
    with pytest.raises(ValidationError, match="invalid_coordinates"):
        store.save_territorial_data(case["case_id"], 1, community_id="demo", scope="community", source="demo",
                                    latitude=number, longitude=0)
    assert store.get_territorial_data(case["case_id"], 1) == []


def test_restricted_patient_cannot_be_reassigned_and_queries_are_parameterized(store):
    marker = "FICTICIO'); DROP TABLE cases; --"
    first = _case(store, nombre_apellido=marker, ci="0009")
    second = _case(store, ci="0009")
    assert second["warnings"] == ("possible_duplicate_patient",)
    assert store.get_case(first["case_id"], include_private=True)["identity"]["nombre_apellido"] == marker
    assert len(store.list_cases()) == 2
    patient_id = store.get_case(second["case_id"], include_private=True)["patient_id"]
    with pytest.raises(ReferenceError, match="patient_mismatch"):
        store.save_case(CaseDraft(case_id=first["case_id"], patient_id=patient_id), 1)
    with pytest.raises(ValidationError, match="invalid_uuid") as failure:
        store.get_case(marker)
    assert marker not in str(failure.value)


def test_version_conflicts_and_database_immutability(store):
    first = _case(store)
    case_id = first["case_id"]
    assert store.save_case(CaseDraft(case_id=case_id), 1)["version"] == 2
    with pytest.raises(VersionConflict) as conflict:
        store.save_case(CaseDraft(case_id=case_id), 1)
    assert conflict.value.current_version == 2
    with pytest.raises(VersionConflict):
        store.save_case(CaseDraft(case_id=case_id), None)
    with closing(sqlite3.connect(store.path)) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        with pytest.raises(sqlite3.IntegrityError, match="immutable_row"), connection:
            connection.execute("UPDATE case_versions SET payload_json = '{}' WHERE case_id = ?", (case_id,))
        with pytest.raises(sqlite3.IntegrityError, match="immutable_row"), connection:
            connection.execute("DELETE FROM audit_log")
        with pytest.raises(sqlite3.IntegrityError, match="invalid_case_pointer"), connection:
            connection.execute("UPDATE cases SET current_version = 1 WHERE case_id = ?", (case_id,))
        with pytest.raises(sqlite3.IntegrityError, match="invalid_case_version"), connection:
            connection.execute("""
                INSERT INTO case_versions
                SELECT case_id, 9, record_status, payload_json, field_status_json,
                       provenance_json, representations_json, updated_at, schema_version
                FROM case_versions WHERE case_id = ? AND version = 2
            """, (case_id,))
    assert [item["version"] for item in store.get_case_history(case_id)] == [1, 2]


def test_two_connections_race_for_one_expected_version(store):
    case_id = _case(store)["case_id"]
    ready = Barrier(2, timeout=5)

    def edit(age):
        other = Storage(store.path)
        ready.wait()
        draft = CaseDraft(case_id=case_id, values={"edad": age}, field_status={"edad": "observed"})
        try:
            return other.save_case(draft, 1)["version"], age
        except VersionConflict as error:
            return error.current_version, None

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(edit, (48, 49)))
    assert all(version == 2 for version, _ in results)
    assert sum(age is None for _, age in results) == 1
    assert store.get_case(case_id)["values"]["edad"] == next(age for _, age in results if age is not None)
    assert len(store.get_case_history(case_id)) == 2
    assert len(_audit(store.path)) == 2


def test_real_sql_failure_rolls_back_private_case_pointer_identity_and_audit(store):
    current = _case(store, ci="0008")
    cid = current["case_id"]
    before = store.get_case(cid, include_private=True)
    with closing(sqlite3.connect(store.path)) as connection, connection:
        connection.execute("""
            CREATE TRIGGER test_fail_audit BEFORE INSERT ON audit_log
            BEGIN SELECT RAISE(ABORT, 'FICTICIO_NO_EXPONER'); END
        """)
    incoming = {"ci": "0011", "observaciones": "FICTICIO_NO_EXPONER"}
    draft = CaseDraft(case_id=cid, values=incoming, field_status=dict.fromkeys(incoming, "observed"))
    for invalid, expected in ((draft, 1), (replace(draft, case_id=None), None)):
        with pytest.raises(WriteError, match="constraint_violation") as error:
            store.save_case(invalid, expected)
        assert "FICTICIO_NO_EXPONER" not in str(error.value)
    assert store.get_case(cid, include_private=True) == before
    assert len(store.get_case_history(cid)) == len(_audit(store.path)) == len(store.list_cases()) == 1
    with closing(sqlite3.connect(store.path)) as connection:
        assert connection.execute("SELECT count(*) FROM patients_private").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM case_private").fetchone()[0] == 1  # estado privado del CI inicial
    store.check_integrity()


def test_when_database_is_busy_the_same_draft_can_be_retried(store):
    case_id = _case(store)["case_id"]
    draft = CaseDraft(case_id=case_id, values={"edad": 31}, field_status={"edad": "observed"})
    short = Storage(store.path, busy_timeout_ms=5)
    with closing(sqlite3.connect(store.path)) as external, external:
        external.execute("BEGIN IMMEDIATE")
        with pytest.raises(WriteError, match="database_busy"):
            short.save_case(draft, 1)
    assert draft.values == {"edad": 31} and store.get_case(case_id)["version"] == 1
    assert short.save_case(draft, 1)["version"] == 2


def test_lab_zero_null_unit_rejection_and_corrections_are_versioned(store):
    case = _case(store)
    cid = case["case_id"]
    sample = store.save_lab_sample(cid, 1, LabSample("cabello", "2026-07-11", "2026-07-12", 2.5),
                                   provenance={"source": "fixture"})
    result = LabResult(sample, "Hg", 0, "µg/g", 1, "fixture:hair")
    zero = store.save_lab_result(cid, 1, result, canonical_value=0, canonical_unit="ug/g",
                                 conversion_rule="unit_spelling")
    missing = store.save_lab_result(cid, 1, replace(result, original_value=None, original_unit=None, validated=None))
    panel = store.save_lab_panel(cid, 1, [(LAB_FIELDS[0], zero)], preanalytic_sample_id=sample, provenance={})
    projected = store.get_lab_panel(panel)["projection"]
    assert projected[LAB_FIELDS[0]] == 0 and projected[f"{LAB_FIELDS[0]}_unidad"] == "ug/g"
    assert projected["EXT_67d_longitud_segmento_cabello_cm"] == 2.5

    store.save_case(CaseDraft(case_id=cid), 1)
    corrected = store.save_lab_result(cid, 2, replace(result, original_value=1.25), supersedes_result_id=zero)
    new_panel = store.save_lab_panel(cid, 2, [(LAB_FIELDS[0], corrected)], provenance={})
    assert store.get_lab_panel(new_panel)["projection"][LAB_FIELDS[0]] == 1.25
    assert store.get_lab_panel(panel)["projection"][LAB_FIELDS[0]] == 0

    history = {row["result_id"]: row for row in store.get_lab_history(cid, 2)["lab_results"]}
    assert history[zero]["original_unit"] == "µg/g" and history[zero]["canonical_value"] == 0
    assert history[missing]["original_value"] is None and history[missing]["validated"] is None
    assert history[corrected]["supersedes_result_id"] == zero
    assert len(store.get_lab_history(cid, 1)["lab_results"]) == 2
    store.check_integrity()


def test_panel_rejects_cross_case_future_duplicate_and_incompatible_references(store):
    first, second = _case(store)["case_id"], _case(store)["case_id"]
    assert store.get_case(first, include_private=True)["patient_id"] != store.get_case(second, include_private=True)["patient_id"]
    sample = store.save_lab_sample(first, 1, LabSample("orina"), provenance={})
    mass = store.save_lab_result(first, 1, LabResult(sample, "Hg", 5, "ug/g", 0, "fixture"))
    with pytest.raises(ValidationError, match="unauthorized_lab_conversion"):
        store.save_lab_result(first, 1, LabResult(sample, "Hg", 5, "ug/g", 0, "fixture"),
                              canonical_value=5, canonical_unit="ug/g Cr", conversion_rule="unit_spelling")
    with pytest.raises(ValidationError, match="incompatible_lab_unit"):
        store.save_lab_panel(first, 1, [("lab_hg_orina_ug_g_cr", mass)], provenance={})
    with pytest.raises(ValidationError, match="ambiguous_panel_selection"):
        store.save_lab_panel(first, 1, [("lab_hg_orina_ug_g", mass)] * 2, provenance={})
    with pytest.raises(ReferenceError, match="lab_reference_outside_scope"):
        store.save_lab_panel(second, 1, [("lab_hg_orina_ug_g", mass)], provenance={})
    with pytest.raises(ReferenceError, match="lab_reference_outside_scope"):
        store.save_lab_result(second, 1, LabResult(sample, "Hg", 5, "ug/g", 0, "fixture"))
    store.save_case(CaseDraft(case_id=first), 1)
    future = store.save_lab_result(first, 2, LabResult(sample, "Hg", 5, "ug/g", 0, "fixture"))
    with pytest.raises(ReferenceError, match="lab_reference_outside_scope"):
        store.save_lab_panel(first, 1, [("lab_hg_orina_ug_g", future)], provenance={})
    with closing(sqlite3.connect(store.path)) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"), connection:
            connection.execute("""
                INSERT INTO lab_panels (panel_id, case_id, case_version, created_at,
                                       provenance_json, lab_hg_orina_ug_g_result_id)
                VALUES (?, ?, 1, '2026-07-15T00:00:00+00:00', '{}', ?)
            """, (str(uuid4()), second, mass))
    assert store.get_lab_history(first, 2)["lab_panels"] == []


def _prediction_args(store, case_id):
    case = store.get_case(case_id, 1)
    projection = project_prelab(case["values"], case["field_status"], vocabularies={})
    snapshot = {key: projection[key] for key in ("model", "normative")}
    digest = hashlib.sha256((ROOT / "models/manifest.json").read_bytes()).hexdigest()
    return {"input_snapshot": snapshot, "input_sha256": snapshot_sha256(snapshot),
            "manifest_sha256": digest, "result": {"m1": {"score": 0.5}}}


def test_prediction_hash_scope_privacy_and_immutability(store):
    cid = _case(store, cargo_notificador="FICTICIO_PRIVADO")["case_id"]
    other = _case(store)["case_id"]
    arguments = _prediction_args(store, cid)
    prediction = store.save_prediction(cid, 1, **arguments)
    assert store.get_prediction(prediction)["input_snapshot"] == arguments["input_snapshot"]
    assert "FICTICIO_PRIVADO" not in json.dumps(store.get_prediction(prediction))
    panel = store.save_lab_panel(other, 1, [], provenance={})
    with pytest.raises(ReferenceError, match="panel_outside_evaluation_scope"):
        store.save_prediction(cid, 1, panel_id=panel, **arguments)
    with pytest.raises(ValidationError, match="input_hash_mismatch"):
        store.save_prediction(cid, 1, **(arguments | {"input_sha256": "0" * 64}))
    with pytest.raises(ValidationError, match="manifest_hash_mismatch"):
        store.save_prediction(cid, 1, **(arguments | {"manifest_sha256": "0" * 64}))
    corrupted = arguments["input_snapshot"] | {"model": arguments["input_snapshot"]["model"] | {"edad": 99}}
    with pytest.raises(ValidationError, match="unauthorized_prediction_snapshot"):
        store.save_prediction(cid, 1, **(arguments | {
            "input_snapshot": corrupted, "input_sha256": snapshot_sha256(corrupted),
        }))
    with pytest.raises(ValidationError, match="private_json_field"):
        store.save_prediction(cid, 1, **(arguments | {"input_snapshot": {"nested": [{"observaciones": "FICTICIO"}]}}))
    with closing(sqlite3.connect(store.path)) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="immutable_row"), connection:
            connection.execute("DELETE FROM predictions WHERE prediction_id = ?", (prediction,))
    assert store.get_prediction(prediction)["result"]["m1"]["score"] == 0.5


def test_prediction_panel_snapshot_and_cutoff(store):
    cid = _case(store)["case_id"]
    cutoff = datetime.fromisoformat(store.get_case(cid)["updated_at"])
    sample = store.save_lab_sample(cid, 1, LabSample("sangre"), provenance={})
    result = store.save_lab_result(cid, 1, LabResult(sample, "Hg", 5, "ug/L", 1, "fixture"))
    panel = store.save_lab_panel(cid, 1, [("lab_hg_sangre_ug_l", result)], provenance={})
    arguments = _prediction_args(store, cid)
    snapshot = arguments["input_snapshot"] | {"laboratory": store.get_lab_panel(panel)["projection"]}
    arguments.update(input_snapshot=snapshot, input_sha256=snapshot_sha256(snapshot), panel_id=panel)
    with pytest.raises(ReferenceError, match="panel_outside_evaluation_scope"):
        store.save_prediction(cid, 1, **arguments, evaluated_at=cutoff)
    prediction = store.save_prediction(cid, 1, **arguments)
    assert store.get_prediction(prediction)["panel_id"] == panel


def test_geography_is_unique_per_scope_and_version(store):
    cid = _case(store)["case_id"]
    settings = {"community_id": "synthetic-settlement", "scope": "community", "source": "fixture"}
    first = store.save_territorial_data(cid, 1, **settings)
    facility = store.save_territorial_data(cid, 1, **(settings | {"scope": "facility"}), latitude=0, longitude=0)
    with pytest.raises(WriteError, match="constraint_violation"):
        store.save_territorial_data(cid, 1, **settings)
    store.save_case(CaseDraft(case_id=cid), 1)
    second = store.save_territorial_data(cid, 2, **settings, latitude=-12.5, longitude=-62.5, accuracy_m=20)
    original = store.get_territorial_data(cid, 1)
    assert [(item["geo_id"], item["latitude"]) for item in original] == [(first, None), (facility, 0)]
    assert store.get_territorial_data(cid, 2)[0]["geo_id"] == second
    assert [(case["case_id"], case["version"]) for case in store.list_cases()] == [(cid, 2)]


@pytest.mark.parametrize("wal", (False, True))
def test_backup_restore_active_rejection_and_preserved_recovery(tmp_path, wal):
    storage = Storage(tmp_path / "active.db", wal=wal)
    storage.initialize_database()
    cid = _case(storage, ci="0008")["case_id"]
    backup = storage.backup_database(tmp_path / "backup.db")
    with pytest.raises(BackupError, match="destination_exists"):
        storage.backup_database(backup)
    fresh = Storage(tmp_path / "restored.db")
    assert fresh.restore_database(backup).recovery_path is None
    assert fresh.get_case(cid, include_private=True)["identity"]["ci"] == "0008"
    storage.save_case(CaseDraft(case_id=cid), 1)
    with pytest.raises(BackupError, match="destination_exists"):
        storage.restore_database(backup)
    with closing(sqlite3.connect(storage.path)) as external, external:
        external.execute("BEGIN")
        assert external.execute("SELECT current_version FROM cases").fetchone()[0] == 2
        with pytest.raises(BackupError, match="destination_active"):
            storage.restore_database(backup, replace=True)
    assert storage.get_case(cid)["version"] == 2
    assert not (tmp_path / "backups").exists()
    restored = storage.restore_database(backup, replace=True)
    assert restored.recovery_path is not None
    assert Storage(restored.recovery_path).get_case(cid)["version"] == 2
    assert storage.get_case(cid)["version"] == 1
    storage.check_integrity()
    Storage(restored.recovery_path).check_integrity()


def test_restore_rejects_corruption_and_bad_foreign_keys(store, tmp_path):
    cid = _case(store)["case_id"]
    bad = tmp_path / "damaged.db"
    bad.write_bytes(b"invalid sqlite bytes")
    before = store.path.read_bytes()
    with pytest.raises(BackupError, match="invalid_backup"):
        store.restore_database(bad, replace=True)
    assert store.path.read_bytes() == before
    invalid_fk = store.backup_database(tmp_path / "invalid-fk.db")
    # Simula una copia producida por un cliente externo sin la configuración de T02.
    with closing(sqlite3.connect(invalid_fk)) as external, external:
        assert external.execute("PRAGMA foreign_keys").fetchone()[0] == 0
        external.execute("""
            INSERT INTO cases (case_id, patient_id, current_version, record_status, created_at)
            VALUES (?, ?, 1, 'draft', '2026-01-01T00:00:00+00:00')
        """, (str(uuid4()), str(uuid4())))
    with pytest.raises(BackupError, match="foreign_key_check_failed"):
        store.restore_database(invalid_fk, replace=True)
    invalid_version = store.backup_database(tmp_path / "unknown-version.db")
    with closing(sqlite3.connect(invalid_version)) as external, external:
        external.execute("PRAGMA user_version = 99")
    with pytest.raises(SchemaError, match="unsupported_schema"):
        store.restore_database(invalid_version, replace=True)
    assert store.path.read_bytes() == before
    assert store.get_case(cid)["version"] == 1
    store.check_integrity()


def test_sql_json_and_immutable_insert_constraints(store):
    cid = _case(store)["case_id"]
    with closing(sqlite3.connect(store.path)) as direct:
        direct.execute("PRAGMA foreign_keys = ON")
        assert direct.execute("PRAGMA recursive_triggers").fetchone()[0] == 0
        with pytest.raises(sqlite3.IntegrityError, match="json_valid"), direct:
            direct.execute(
                "INSERT INTO patients_private VALUES (?, ?, '2026-01-01T00:00:00+00:00')",
                (str(uuid4()), '{"value":NaN}'),
            )
        with pytest.raises(sqlite3.IntegrityError, match="immutable_row"), direct:
            direct.execute("""
                INSERT OR REPLACE INTO audit_log
                SELECT event_id, case_id, case_version, 'overwrite', created_at, metadata_json
                FROM audit_log WHERE case_id = ?
            """, (cid,))
    assert _audit(store.path) == [("case_saved", "{}")]


def test_wal_backup_copies_only_committed_data(tmp_path):
    storage = Storage(tmp_path / "wal.db", wal=True)
    storage.initialize_database()
    cid = _case(storage, ci="0009")["case_id"]
    with closing(sqlite3.connect(storage.path)) as writer:
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("UPDATE patients_private SET identity_json = ?", ('{"ci":"FICTICIO_NO_CONFIRMADO"}',))
        backup = storage.backup_database(tmp_path / "during-write.db")
        writer.rollback()
    restored = Storage(tmp_path / "restored-wal.db")
    restored.restore_database(backup)
    assert restored.get_case(cid, include_private=True)["identity"]["ci"] == "0009"
    restored.check_integrity()


def test_restore_recovers_original_after_failed_verification(store, tmp_path, monkeypatch):
    import app.storage as persistence

    cid = _case(store)["case_id"]
    backup = store.backup_database(tmp_path / "previous.db")
    store.save_case(CaseDraft(case_id=cid), 1)
    original_verifier = persistence._verify_database
    observed_versions = []

    def fail_once(connection):
        source = Path(connection.execute("PRAGMA database_list").fetchone()["file"])
        if source == store.path:
            observed_versions.append(connection.execute("SELECT current_version FROM cases").fetchone()[0])
            if len(observed_versions) == 1:
                raise BackupError("fixture_verification_failure")
        return original_verifier(connection)

    with monkeypatch.context() as patch:
        patch.setattr(persistence, "_verify_database", fail_once)
        with pytest.raises(BackupError, match="restore_verification_failed") as failure:
            store.restore_database(backup, replace=True)
    assert observed_versions == [1, 2]
    assert store.get_case(cid)["version"] == 2
    assert Storage(failure.value.recovery_path).get_case(cid)["version"] == 2
    store.check_integrity()
