"""Persistencia SQLite para el contrato de captura v0.2.0."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from collections.abc import Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from math import isfinite
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import UUID, uuid4

from app.capture_contract import (
    CAPTURE_SCHEMA,
    OPERATIONAL_FIELDS,
    PRIVATE_FIELDS,
    ContractError,
    LabResult,
    LabSample,
    OriginalRepresentation,
    _LAB_MATRICES,
    _validate_sample,
    canonical_representation,
    project_lab_panel,
    project_prelab,
    unit,
    validate_capture,
    validate_record,
)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATABASE = ROOT / "data/local/vigilancia.db"
SCHEMA_VERSION = 1
APPLICATION_ID = 0x564D424F
CAPTURE_VERSION = CAPTURE_SCHEMA["capture_contract_version"]
TABLES = frozenset({
    "patients_private", "cases", "case_versions", "case_private", "lab_panels",
    "lab_samples", "lab_results", "predictions", "territorial_data", "audit_log",
})
IMMUTABLE_KEYS = {
    "case_versions": ("case_id", "version"),
    "case_private": ("case_id", "case_version"),
    "lab_samples": ("sample_id",),
    "lab_results": ("result_id",),
    "lab_panels": ("panel_id",),
    "predictions": ("prediction_id",),
    "territorial_data": ("geo_id",),
    "audit_log": ("event_id",),
}
RECORD_STATES = ("draft", "validated", "archived")
IDENTITY_FIELDS = frozenset({"nombre_apellido", "ci", "telefono", "nombre_padres_apoderados"})
EXTRA_PRIVATE_FIELDS = frozenset({"other_exposure_text", "transcripcion", "evidencia_nlp"})
RESTRICTED_KEYS = PRIVATE_FIELDS | EXTRA_PRIVATE_FIELDS | {
    "identity", "identity_json", "patient_id", "private", "private_json", "evidence", "transcript",
}
LAB_FIELDS = tuple(_LAB_MATRICES)
LAB_UNITS = {item["field_id"]: item["unit"] for item in OPERATIONAL_FIELDS if "unit_field" in item}


class StorageError(Exception):
    """Código estable para la UI. El mensaje carece de datos del registro."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class ValidationError(StorageError):
    def __init__(self, code: str, *, fields: dict[str, str] | None = None):
        # Solo se adjuntan identificadores y códigos producidos por el contrato.
        self.fields = fields or {}
        super().__init__(code)


class VersionConflict(StorageError):
    def __init__(self, current_version: int | None):
        self.current_version = current_version
        super().__init__("version_conflict")


class ReferenceError(StorageError):
    pass


class WriteError(StorageError):
    pass


class SchemaError(StorageError):
    pass


class BackupError(StorageError):
    def __init__(self, code: str, *, recovery_path: Path | None = None):
        self.recovery_path = recovery_path
        super().__init__(code)


@dataclass(frozen=True)
class CaseDraft:
    values: Mapping[str, object] = field(default_factory=dict)
    field_status: Mapping[str, str] = field(default_factory=dict)
    field_provenance: Mapping[str, dict] = field(default_factory=dict)
    field_representations: Mapping[str, OriginalRepresentation] = field(default_factory=dict)
    private: Mapping[str, object] = field(default_factory=dict)
    case_id: str | None = None
    patient_id: str | None = None
    record_status: str = "draft"


@dataclass(frozen=True)
class RestoreResult:
    path: Path
    recovery_path: Path | None


def _timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def _uuid(value: str | None = None) -> str:
    if value is None:
        return str(uuid4())
    if not isinstance(value, str):
        raise ValidationError("invalid_uuid")
    try:
        return str(UUID(value))
    except ValueError:
        raise ValidationError("invalid_uuid") from None


def _version(value: int) -> int:
    if type(value) is not int or not 0 < value < 2**63:
        raise ValidationError("invalid_version")
    return value


def _text(value: object) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        value.encode("utf-8")
    except UnicodeError:
        return False
    return True


def _finite(value: object) -> bool:
    try:
        return type(value) in (int, float) and isfinite(value) and float(value) == value
    except OverflowError:
        return False


def _real(value: float | None) -> float | None:
    return float(value) if value is not None else None


def _check_json(value: object, *, public: bool) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValidationError("invalid_json")
            if public and key in RESTRICTED_KEYS:
                raise ValidationError("private_json_field")
            _check_json(item, public=public)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _check_json(item, public=public)


def _json(value: Mapping, *, public: bool = False) -> str:
    if not isinstance(value, Mapping):
        raise ValidationError("invalid_json")
    try:
        document = dict(value)
        _check_json(document, public=public)
        encoded = json.dumps(document, allow_nan=False, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        encoded.encode("utf-8")
        return encoded
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise ValidationError("invalid_json") from None


def snapshot_sha256(snapshot: Mapping) -> str:
    return hashlib.sha256(_json(snapshot, public=True).encode("utf-8")).hexdigest()


def _table_names(connection: sqlite3.Connection) -> set[str]:
    return {row[0] for row in connection.execute(
        "SELECT name FROM sqlite_schema WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    )}


def _require_schema(connection: sqlite3.Connection) -> None:
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    application = connection.execute("PRAGMA application_id").fetchone()[0]
    if version != SCHEMA_VERSION or application != APPLICATION_ID or _table_names(connection) != TABLES:
        raise SchemaError("unsupported_schema")


def _verify_database(connection: sqlite3.Connection) -> None:
    _require_schema(connection)
    if [row[0] for row in connection.execute("PRAGMA integrity_check")] != ["ok"]:
        raise BackupError("integrity_check_failed")
    if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise BackupError("foreign_key_check_failed")


def _reserve_database(path: Path) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return False
    os.close(descriptor)
    return True


def _apply_schema(connection: sqlite3.Connection) -> None:
    statements = Path(__file__).with_name("storage_schema.sql").read_text(encoding="utf-8")
    statement = ""
    for line in statements.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            connection.execute(statement)
            statement = ""
    if statement.strip():
        raise SchemaError("invalid_schema_script")
    for table, keys in IMMUTABLE_KEYS.items():
        same_key = " AND ".join(f"{key} = NEW.{key}" for key in keys)
        connection.execute(f"""
            CREATE TRIGGER {table}_immutable_replace BEFORE INSERT ON {table}
            WHEN EXISTS (SELECT 1 FROM {table} WHERE {same_key})
            BEGIN
                SELECT RAISE(ABORT, 'immutable_row');
            END
        """)
        for action in ("UPDATE", "DELETE"):
            connection.execute(f"""
                CREATE TRIGGER {table}_immutable_{action.lower()} BEFORE {action} ON {table}
                BEGIN
                    SELECT RAISE(ABORT, 'immutable_row');
                END
            """)
    connection.execute(f"PRAGMA application_id = {APPLICATION_ID}")
    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def _case_version(connection: sqlite3.Connection, case_id: str, version: int) -> sqlite3.Row:
    row = connection.execute("SELECT * FROM case_versions WHERE case_id = ? AND version = ?",
                             (case_id, _version(version))).fetchone()
    if row is None:
        raise ReferenceError("case_version_not_found")
    return row


def _audit(connection: sqlite3.Connection, case_id: str, version: int, action: str, created_at: str,
           *, duplicate: bool = False) -> None:
    metadata = {"possible_duplicate_patient": True} if duplicate else {}
    connection.execute("INSERT INTO audit_log VALUES (?, ?, ?, ?, ?, ?)",
                       (_uuid(), case_id, version, action, created_at, _json(metadata)))


def _case_payload(draft: CaseDraft) -> tuple[dict, dict, dict, dict, dict, dict]:
    if draft.record_status not in RECORD_STATES:
        raise ValidationError("invalid_record_status")
    values = dict(draft.values)
    statuses = dict(draft.field_status)
    if set(draft.private) - EXTRA_PRIVATE_FIELDS:
        raise ValidationError("invalid_private_field")
    if any(not isinstance(prov, dict) for prov in draft.field_provenance.values()):
        raise ValidationError("invalid_field_provenance")
    if set(draft.field_provenance) - (values.keys() | statuses.keys()):
        raise ValidationError("unknown_provenance_field")
    if any(not isinstance(rep, OriginalRepresentation) for rep in draft.field_representations.values()):
        raise ValidationError("invalid_field_representation")

    validation = validate_capture(values, statuses, finalizing=draft.record_status == "validated",
                                  representations=draft.field_representations)
    if validation["errors"] or (draft.record_status == "validated" and validation["backend_errors"]):
        accepted_codes = {key: code for key, code in validation["errors"].items() if code != "unknown_field"}
        if draft.record_status == "validated":
            accepted_codes.update(dict.fromkeys(validation["backend_errors"], "backend_validation"))
        raise ValidationError("invalid_capture", fields=accepted_codes)

    identity = {key: value for key, value in values.items() if key in IDENTITY_FIELDS}
    private_values = {key: value for key, value in values.items() if key in PRIVATE_FIELDS - IDENTITY_FIELDS}
    public_values = {key: value for key, value in values.items() if key not in PRIVATE_FIELDS}
    private_status = {key: value for key, value in statuses.items() if key in PRIVATE_FIELDS}
    public_status = {key: value for key, value in statuses.items() if key not in PRIVATE_FIELDS}

    public_provenance = {}
    private_provenance = {}
    for key, item in draft.field_provenance.items():
        safe = {}
        if key not in PRIVATE_FIELDS:
            if item.get("source") in ("manual", "nlp_text", "nlp_voice", "import"):
                safe["source"] = item["source"]
            if item.get("review_status") in ("pending", "accepted", "rejected"):
                safe["review_status"] = item["review_status"]
            recorded = item.get("recorded_at")
            if isinstance(recorded, str):
                try:
                    parsed = datetime.fromisoformat(recorded)
                    if parsed.utcoffset() == UTC.utcoffset(None):
                        safe["recorded_at"] = recorded
                except ValueError:
                    pass
        remainder = {name: item[name] for name in item.keys() - safe.keys()}
        if safe:
            public_provenance[key] = safe
        if remainder:
            private_provenance[key] = remainder

    representations = {}
    representation_sources = {}
    for key, source in draft.field_representations.items():
        resolved = canonical_representation(key, source)
        representation_sources[key] = {part: resolved.pop(part) for part in ("provenance", "compatibility_basis")}
        representations[key] = resolved
    private = {
        key: value for key, value in {
            "values": private_values | dict(draft.private), "field_status": private_status,
            "field_provenance": private_provenance, "field_representations": representation_sources,
        }.items() if value
    }
    return identity, public_values, public_status, public_provenance, representations, private


def _decode_case(row: sqlite3.Row) -> dict:
    return {
        "case_id": row["case_id"], "version": row["version"], "record_status": row["record_status"],
        "updated_at": row["updated_at"], "schema_version": row["schema_version"],
        "values": json.loads(row["payload_json"]), "field_status": json.loads(row["field_status_json"]),
        "field_provenance": json.loads(row["provenance_json"]),
        "field_representations": json.loads(row["representations_json"]),
    }


def _private_version(connection: sqlite3.Connection, case_id: str, version: int) -> dict:
    row = connection.execute("SELECT private_json FROM case_private WHERE case_id = ? AND case_version = ?",
                             (case_id, version)).fetchone()
    return json.loads(row[0]) if row else {}


class Storage:
    """Cada operación abre y cierra su conexión. Los fallos de escritura se revierten."""

    def __init__(self, path: str | Path = DEFAULT_DATABASE, *, wal: bool = False, busy_timeout_ms: int = 5000):
        if type(busy_timeout_ms) is not int or not 0 <= busy_timeout_ms <= 2**31 - 1:
            raise ValidationError("invalid_busy_timeout")
        self.path = Path(path).resolve()
        self.journal_mode = "wal" if wal else "delete"
        self.busy_timeout_ms = busy_timeout_ms

    @contextmanager
    def _open(self, path: Path, *, read_only: bool = False, timeout_ms: int | None = None):
        timeout = self.busy_timeout_ms if timeout_ms is None else timeout_ms
        mode = "ro" if read_only else "rw"
        with closing(sqlite3.connect(f"{path.as_uri()}?mode={mode}", uri=True, isolation_level=None,
                                     timeout=timeout / 1000)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA recursive_triggers = ON")
            connection.execute(f"PRAGMA busy_timeout = {timeout}")
            if connection.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
                raise SchemaError("foreign_keys_unavailable")
            if connection.execute("PRAGMA busy_timeout").fetchone()[0] != timeout:
                raise SchemaError("busy_timeout_unavailable")
            yield connection

    @staticmethod
    def _journal(connection: sqlite3.Connection, mode: str) -> None:
        actual = connection.execute("PRAGMA journal_mode").fetchone()[0]
        if actual != mode:
            actual = connection.execute(f"PRAGMA journal_mode = {mode}").fetchone()[0]
        if actual != mode:
            raise WriteError("journal_mode_unavailable")

    @contextmanager
    def _transaction(self, *, write: bool = False):
        try:
            with self._open(self.path) as connection:
                _require_schema(connection)
                self._journal(connection, self.journal_mode)
                connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                with connection:
                    yield connection
        except sqlite3.IntegrityError:
            raise WriteError("constraint_violation") from None
        except sqlite3.Error as error:
            code = getattr(error, "sqlite_errorcode", 0) & 0xFF
            reason = "database_busy" if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) else "database_error"
            raise WriteError(reason) from None

    def initialize_database(self) -> None:
        try:
            _reserve_database(self.path)
            with self._open(self.path) as connection:
                connection.execute("BEGIN IMMEDIATE")
                with connection:
                    version = connection.execute("PRAGMA user_version").fetchone()[0]
                    if version == 0 and not connection.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
                        if connection.execute("PRAGMA application_id").fetchone()[0] != 0:
                            raise SchemaError("unsupported_schema")
                        _apply_schema(connection)
                    _require_schema(connection)
                self._journal(connection, self.journal_mode)
        except (OSError, sqlite3.Error):
            raise WriteError("database_initialization_failed") from None

    def save_case(self, draft: CaseDraft, expected_version: int | None) -> dict:
        identity, values, statuses, provenance, representations, private = _case_payload(draft)
        documents = tuple(_json(item, public=True) for item in (values, statuses, provenance, representations))
        private_json = _json(private)
        if expected_version is not None:
            _version(expected_version)
            if draft.case_id is None:
                raise ValidationError("missing_case_id")
        case_id = _uuid(draft.case_id)
        requested_patient = _uuid(draft.patient_id) if draft.patient_id is not None else None
        with self._transaction(write=True) as connection:
            case = connection.execute("SELECT patient_id, current_version FROM cases WHERE case_id = ?",
                                      (case_id,)).fetchone()
            current = case["current_version"] if case else None
            if current != expected_version:
                raise VersionConflict(current)
            patient_id = case["patient_id"] if case else requested_patient or _uuid()
            if requested_patient is not None and requested_patient != patient_id:
                raise ReferenceError("patient_mismatch")
            updated = _timestamp()
            version = 1 if current is None else current + 1
            patient = connection.execute("SELECT identity_json FROM patients_private WHERE patient_id = ?",
                                         (patient_id,)).fetchone()
            duplicate = False
            if identity.get("ci"):
                duplicate = connection.execute(
                    "SELECT 1 FROM patients_private WHERE patient_id <> ? AND json_extract(identity_json, '$.ci') = ?",
                    (patient_id, identity["ci"]),
                ).fetchone() is not None
            if patient is None:
                connection.execute("INSERT INTO patients_private VALUES (?, ?, ?)",
                                   (patient_id, _json(identity), updated))
            elif identity:
                connection.execute("UPDATE patients_private SET identity_json = ? WHERE patient_id = ?",
                                   (_json(json.loads(patient[0]) | identity), patient_id))

            if case is None:
                connection.execute("INSERT INTO cases VALUES (?, ?, ?, ?, ?)",
                                   (case_id, patient_id, version, draft.record_status, updated))
            connection.execute("INSERT INTO case_versions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                               (case_id, version, draft.record_status, *documents, updated, CAPTURE_VERSION))
            if private:
                connection.execute("INSERT INTO case_private VALUES (?, ?, ?)", (case_id, version, private_json))
            if case is not None:
                updated_case = connection.execute(
                    "UPDATE cases SET current_version = ?, record_status = ? WHERE case_id = ? AND current_version = ?",
                    (version, draft.record_status, case_id, current),
                )
                if updated_case.rowcount != 1:
                    raise VersionConflict(current)
            _audit(connection, case_id, version, "case_saved", updated, duplicate=duplicate)

        result = {"case_id": case_id, "version": version, "record_status": draft.record_status, "updated_at": updated}
        if duplicate:
            result["warnings"] = ("possible_duplicate_patient",)
        return result

    def get_case(self, case_id: str, version: int | None = None, *, include_private: bool = False) -> dict:
        case_id = _uuid(case_id)
        with self._transaction() as connection:
            case = connection.execute("SELECT * FROM cases WHERE case_id = ?", (case_id,)).fetchone()
            if case is None:
                raise ReferenceError("case_not_found")
            row = _case_version(connection, case_id, case["current_version"] if version is None else version)
            result = _decode_case(row)
            if include_private:
                patient = connection.execute("SELECT identity_json FROM patients_private WHERE patient_id = ?",
                                             (case["patient_id"],)).fetchone()
                result["patient_id"] = case["patient_id"]
                result["identity"] = json.loads(patient[0])
                result["private"] = _private_version(connection, case_id, row["version"])
        return result

    def list_cases(self) -> list[dict]:
        with self._transaction() as connection:
            rows = connection.execute("""
                SELECT cases.case_id, cases.current_version AS version, cases.record_status,
                       cases.created_at, case_versions.updated_at
                FROM cases JOIN case_versions
                    ON cases.case_id = case_versions.case_id AND cases.current_version = case_versions.version
                ORDER BY cases.created_at, cases.case_id
            """)
            return [dict(row) for row in rows]

    def get_case_history(self, case_id: str) -> list[dict]:
        with self._transaction() as connection:
            rows = connection.execute("SELECT * FROM case_versions WHERE case_id = ? ORDER BY version", (_uuid(case_id),))
            return [_decode_case(row) for row in rows]

    def save_lab_sample(
        self, case_id: str, case_version: int, sample: LabSample, *,
        provenance: Mapping, supersedes_sample_id: str | None = None,
    ) -> str:
        case_id = _uuid(case_id)
        if not isinstance(sample, LabSample) or sample.matrix not in _LAB_MATRICES.values():
            raise ValidationError("invalid_sample_matrix")
        try:
            _validate_sample(sample, "lab_sample")
        except ContractError as error:
            raise ValidationError(error.code) from None
        if sample.hair_segment_cm is not None and not _finite(sample.hair_segment_cm):
            raise ValidationError("invalid_hair_segment")
        provenance_json = _json(provenance, public=True)
        sample_id = _uuid()
        replacement = _uuid(supersedes_sample_id) if supersedes_sample_id is not None else None
        with self._transaction(write=True) as connection:
            created = _write_timestamp(connection, case_id, case_version)
            if replacement is not None:
                _visible_lab_row(connection, "lab_samples", replacement, case_id, case_version, created)
            connection.execute("INSERT INTO lab_samples VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
                sample_id, case_id, case_version, sample.matrix, sample.sample_date, sample.sent_date,
                _real(sample.hair_segment_cm), created, provenance_json, replacement,
            ))
            _audit(connection, case_id, case_version, "lab_sample_saved", created)
        return sample_id

    def save_lab_result(
        self, case_id: str, case_version: int, result: LabResult, *,
        provenance: Mapping | None = None, canonical_value: float | None = None,
        canonical_unit: str | None = None, conversion_rule: str | None = None,
        supersedes_result_id: str | None = None,
    ) -> str:
        case_id = _uuid(case_id)
        if not isinstance(result, LabResult) or not _text(result.analyte) or not _text(result.provenance):
            raise ValidationError("invalid_lab_result")
        value = result.original_value
        if value is not None and (not _finite(value) or value < 0 or result.original_unit is None):
            raise ValidationError("invalid_original_result")
        if result.original_unit is not None and not _text(result.original_unit):
            raise ValidationError("invalid_original_unit")
        if result.validated is not None and (type(result.validated) is not int or result.validated not in (0, 1)):
            raise ValidationError("invalid_validation_flag")
        if result.validated == 1 and value is None:
            raise ValidationError("validated_result_missing_value")
        if any(part is not None for part in (canonical_value, canonical_unit, conversion_rule)):
            authorized = (
                _finite(canonical_value) and value is not None and canonical_value == value
                and isinstance(canonical_unit, str) and canonical_unit in LAB_UNITS.values()
                and unit(canonical_unit) == unit(result.original_unit)
                and conversion_rule in ("identity", "unit_spelling")
                and (conversion_rule == "unit_spelling" or canonical_unit == result.original_unit)
            )
            if not authorized:
                raise ValidationError("unauthorized_lab_conversion")
        if provenance is not None and not isinstance(provenance, Mapping):
            raise ValidationError("invalid_json")
        metadata = dict(provenance) if provenance is not None else {}
        provenance_json = _json({"reference": result.provenance, "metadata": metadata}, public=True)
        sample_id = _uuid(result.sample_id)
        result_id = _uuid()
        replacement = _uuid(supersedes_result_id) if supersedes_result_id is not None else None
        with self._transaction(write=True) as connection:
            created = _write_timestamp(connection, case_id, case_version)
            sample = _visible_lab_row(connection, "lab_samples", sample_id, case_id, case_version, created)
            if canonical_unit is not None and not any(
                _LAB_MATRICES[slot] == sample["matrix"] and expected_unit == canonical_unit
                for slot, expected_unit in LAB_UNITS.items()
            ):
                raise ValidationError("canonical_unit_incompatible_with_sample")
            if replacement is not None:
                previous = _visible_lab_row(connection, "lab_results", replacement, case_id, case_version, created)
                if previous["sample_id"] != sample_id:
                    raise ReferenceError("replacement_sample_mismatch")
            connection.execute("INSERT INTO lab_results VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
                result_id, case_id, case_version, sample_id, result.analyte, _real(value), result.original_unit,
                _real(canonical_value), canonical_unit, conversion_rule, result.validated, created, provenance_json,
                replacement,
            ))
            _audit(connection, case_id, case_version, "lab_result_saved", created)
        return result_id

    def get_lab_history(self, case_id: str, version: int) -> dict:
        """Entrega las filas disponibles por versión sin seleccionar una medición."""
        case_id = _uuid(case_id)
        with self._transaction() as connection:
            _case_version(connection, case_id, version)
            return {
                table: [_decode_provenance(row) for row in connection.execute(
                    f"SELECT * FROM {table} WHERE case_id = ? AND case_version <= ? ORDER BY case_version, created_at",
                    (case_id, version),
                )]
                for table in ("lab_samples", "lab_results", "lab_panels")
            }

    def save_lab_panel(
        self, case_id: str, case_version: int, selected: Sequence[tuple[str, str]], *,
        preanalytic_sample_id: str | None = None, provenance: Mapping,
    ) -> str:
        case_id = _uuid(case_id)
        selection = [(slot, _uuid(result_id)) for slot, result_id in selected]
        reference = _uuid(preanalytic_sample_id) if preanalytic_sample_id is not None else None
        panel_id = _uuid()
        provenance_json = _json(provenance, public=True)
        with self._transaction(write=True) as connection:
            created = _write_timestamp(connection, case_id, case_version)
            _project_panel(connection, case_id, case_version, created, selection, reference)
            by_slot = dict(selection)
            connection.execute("INSERT INTO lab_panels VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
                panel_id, case_id, case_version, created, provenance_json,
                *(by_slot.get(slot) for slot in LAB_FIELDS), reference,
            ))
            _audit(connection, case_id, case_version, "lab_panel_saved", created)
        return panel_id

    def get_lab_panel(self, panel_id: str) -> dict:
        with self._transaction() as connection:
            row = _panel_row(connection, _uuid(panel_id))
            return _decode_provenance(row) | {"projection": _read_panel_projection(connection, row)}

    def save_prediction(
        self, case_id: str, case_version: int, *, input_snapshot: Mapping, input_sha256: str,
        manifest_sha256: str, result: Mapping, panel_id: str | None = None,
        vocabularies: Mapping[str, Sequence[str]] | None = None, evaluated_at: datetime | None = None,
    ) -> str:
        case_id = _uuid(case_id)
        panel_id = _uuid(panel_id) if panel_id is not None else None
        serialized = _json(input_snapshot, public=True)
        if hashlib.sha256(serialized.encode("utf-8")).hexdigest() != input_sha256:
            raise ValidationError("input_hash_mismatch")
        try:
            manifest = hashlib.sha256((ROOT / "models/manifest.json").read_bytes()).hexdigest()
        except OSError:
            raise ValidationError("manifest_unavailable") from None
        if manifest != manifest_sha256:
            raise ValidationError("manifest_hash_mismatch")
        result_json = _json(result, public=True)
        prediction_id = _uuid()
        with self._transaction(write=True) as connection:
            row = _case_version(connection, case_id, case_version)
            now = _timestamp()
            cutoff = now if evaluated_at is None else _utc_iso(evaluated_at)
            if not row["updated_at"] <= cutoff <= now:
                raise ReferenceError("case_version_outside_evaluation_cutoff")
            draft = _decode_case(row)
            private = _private_version(connection, case_id, case_version)
            provenance = private.get("field_representations", {})
            original = {
                key: OriginalRepresentation(value["original_value"], value["original_unit"], **provenance[key])
                for key, value in draft["field_representations"].items()
            }
            try:
                prelab = project_prelab(draft["values"], draft["field_status"],
                                        vocabularies=vocabularies or {}, representations=original)
            except ContractError as error:
                raise ValidationError(error.code) from None
            expected = {"model": prelab["model"], "normative": prelab["normative"]}
            if panel_id is not None:
                panel = _panel_row(connection, panel_id)
                if (panel["case_id"] != case_id or panel["case_version"] != case_version
                        or panel["created_at"] > cutoff):
                    raise ReferenceError("panel_outside_evaluation_scope")
                expected["laboratory"] = _read_panel_projection(connection, panel)
            record = expected["model"] | expected["normative"] | expected.get("laboratory", {})
            if not validate_record(record)["valido"]:
                raise ValidationError("invalid_prediction_record")
            if serialized != _json(expected, public=True):
                raise ValidationError("unauthorized_prediction_snapshot")
            connection.execute("INSERT INTO predictions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (
                prediction_id, case_id, case_version, panel_id, serialized, input_sha256, manifest_sha256,
                result_json, cutoff,
            ))
            _audit(connection, case_id, case_version, "prediction_saved", now)
        return prediction_id

    def list_predictions(self, case_id: str, case_version: int) -> list[dict]:
        """Lista metadatos de evaluaciones persistidas, sin instantáneas ni resultados."""
        case_id = _uuid(case_id)
        with self._transaction() as connection:
            _case_version(connection, case_id, case_version)
            rows = connection.execute("""
                SELECT prediction_id, case_id, case_version, panel_id, input_sha256, manifest_sha256, created_at
                FROM predictions WHERE case_id = ? AND case_version = ?
                ORDER BY created_at DESC, prediction_id
            """, (case_id, case_version))
            return [dict(row) for row in rows]

    def get_prediction(self, prediction_id: str) -> dict:
        with self._transaction() as connection:
            row = connection.execute("SELECT * FROM predictions WHERE prediction_id = ?",
                                     (_uuid(prediction_id),)).fetchone()
            if row is None:
                raise ReferenceError("prediction_not_found")
            result = dict(row)
            result["input_snapshot"] = json.loads(result.pop("input_snapshot_json"))
            result["result"] = json.loads(result.pop("result_json"))
            return result

    def save_territorial_data(
        self, case_id: str, case_version: int, *, community_id: str, scope: str, source: str,
        latitude: float | None = None, longitude: float | None = None, accuracy_m: float | None = None,
    ) -> str:
        case_id = _uuid(case_id)
        if scope not in ("community", "facility") or not _text(community_id) or not _text(source):
            raise ValidationError("invalid_territorial_metadata")
        if (latitude is None) != (longitude is None):
            raise ValidationError("incomplete_coordinates")
        if latitude is not None and not (
            _finite(latitude) and _finite(longitude) and -90 <= latitude <= 90 and -180 <= longitude <= 180
        ):
            raise ValidationError("invalid_coordinates")
        if accuracy_m is not None and (not _finite(accuracy_m) or accuracy_m < 0):
            raise ValidationError("invalid_accuracy")
        geo_id = _uuid()
        with self._transaction(write=True) as connection:
            recorded = _write_timestamp(connection, case_id, case_version)
            connection.execute("INSERT INTO territorial_data VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
                geo_id, case_id, case_version, community_id, _real(latitude), _real(longitude),
                scope, source, _real(accuracy_m), recorded,
            ))
            _audit(connection, case_id, case_version, "territorial_data_saved", recorded)
        return geo_id

    def get_territorial_data(self, case_id: str, version: int) -> list[dict]:
        case_id = _uuid(case_id)
        with self._transaction() as connection:
            _case_version(connection, case_id, version)
            return [dict(row) for row in connection.execute("""
                SELECT * FROM territorial_data WHERE case_id = ? AND case_version = ? ORDER BY scope
            """, (case_id, version))]

    def backup_database(self, destination: str | Path) -> Path:
        """Crea una copia coherente y comprobada en un destino nuevo."""
        target = Path(destination).resolve()
        try:
            with self._open(self.path, read_only=True) as source:
                _require_schema(source)
                self._backup_new(source, target)
        except (OSError, sqlite3.Error):
            raise BackupError("backup_failed") from None
        return target

    def restore_database(self, backup: str | Path, *, replace: bool = False) -> RestoreResult:
        """Restaura en esta ruta. El reemplazo requiere modo de mantenimiento."""
        source_path = Path(backup).resolve()
        if source_path == self.path:
            raise BackupError("same_backup_and_destination")
        if self.path.exists() and not replace:
            raise BackupError("destination_exists")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(prefix=".restore-", dir=self.path.parent) as staging:
                staged = Path(staging) / "verified.db"
                self._stage_restore(source_path, staged)
                with self._open(staged, read_only=True) as source:
                    if self.path.exists() and replace:
                        recovery = self._replace_database(source)
                    else:
                        self._backup_new(source, self.path)
                        recovery = None
        except (OSError, sqlite3.Error):
            raise BackupError("restore_failed") from None
        return RestoreResult(self.path, recovery)

    def _stage_restore(self, source_path: Path, staged: Path) -> None:
        try:
            with self._open(source_path, read_only=True) as source:
                _require_schema(source)
                self._backup_new(source, staged)
        except sqlite3.Error:
            raise BackupError("invalid_backup") from None

    def _copy(self, source: sqlite3.Connection, destination: sqlite3.Connection) -> None:
        deadline = monotonic() + self.busy_timeout_ms / 1000

        def on_page(status, remaining, total):
            if (status & 0xFF) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) and monotonic() >= deadline:
                raise BackupError("backup_busy")

        source.backup(destination, pages=64, progress=on_page, sleep=0.01)

    def _backup_new(self, source: sqlite3.Connection, target: Path) -> None:
        if not _reserve_database(target):
            raise BackupError("destination_exists")
        try:
            with self._open(target) as destination:
                self._copy(source, destination)
                self._journal(destination, "delete")
                _verify_database(destination)
        except Exception:
            target.unlink(missing_ok=True)
            raise

    def _replace_database(self, source: sqlite3.Connection) -> Path:
        # DELETE + bloqueo EXCLUSIVE conservado por la conexión antes de respaldar y copiar.
        # SQLite hace la sustitución en su propia transacción, sin renombrar un archivo abierto.
        recovery = self.path.parent / "backups" / f"{self.path.stem}.recovery-{_uuid()}.db"
        with self._open(self.path, timeout_ms=0) as destination:
            try:
                _require_schema(destination)
                destination.execute("PRAGMA locking_mode = EXCLUSIVE")
                self._journal(destination, "delete")
                destination.execute("BEGIN EXCLUSIVE")
                destination.commit()
            except WriteError:
                raise BackupError("destination_active") from None
            except sqlite3.Error as error:
                if getattr(error, "sqlite_errorcode", 0) & 0xFF in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    raise BackupError("destination_active") from None
                raise
            self._backup_new(destination, recovery)
            try:
                self._copy(source, destination)
            except (sqlite3.Error, BackupError):
                raise BackupError("restore_copy_failed", recovery_path=recovery) from None
            try:
                _verify_database(destination)
            except (sqlite3.Error, StorageError):
                try:
                    with self._open(recovery, read_only=True) as original:
                        self._copy(original, destination)
                        _verify_database(destination)
                except (OSError, sqlite3.Error, StorageError):
                    raise BackupError("restore_recovery_failed", recovery_path=recovery) from None
                raise BackupError("restore_verification_failed", recovery_path=recovery) from None
        return recovery

    def check_integrity(self) -> None:
        with self._transaction() as connection:
            _verify_database(connection)


def _utc_iso(instant: datetime) -> str:
    if not isinstance(instant, datetime) or instant.utcoffset() != UTC.utcoffset(None):
        raise ValidationError("invalid_evaluation_time")
    return instant.astimezone(UTC).isoformat(timespec="microseconds")


def _write_timestamp(connection: sqlite3.Connection, case_id: str, version: int) -> str:
    record = _case_version(connection, case_id, version)
    now = _timestamp()
    if record["updated_at"] > now:
        raise ReferenceError("case_version_in_future")
    return now


def _visible_lab_row(
    connection: sqlite3.Connection, table: str, key: str, case_id: str, case_version: int, cutoff: str,
) -> sqlite3.Row:
    id_column = {"lab_samples": "sample_id", "lab_results": "result_id"}[table]
    row = connection.execute(f"""
        SELECT * FROM {table} WHERE {id_column} = ? AND case_id = ? AND case_version <= ? AND created_at <= ?
    """, (key, case_id, case_version, cutoff)).fetchone()
    if row is None:
        raise ReferenceError("lab_reference_outside_scope")
    return row


def _decode_provenance(row: sqlite3.Row) -> dict:
    result = dict(row)
    result["provenance"] = json.loads(result.pop("provenance_json"))
    return result


def _panel_row(connection: sqlite3.Connection, panel_id: str) -> sqlite3.Row:
    row = connection.execute("SELECT * FROM lab_panels WHERE panel_id = ?", (panel_id,)).fetchone()
    if row is None:
        raise ReferenceError("panel_not_found")
    return row


def _read_panel_projection(connection: sqlite3.Connection, panel: sqlite3.Row) -> dict:
    selection = [(slot, panel[f"{slot}_result_id"]) for slot in LAB_FIELDS if panel[f"{slot}_result_id"] is not None]
    return _project_panel(connection, panel["case_id"], panel["case_version"], panel["created_at"], selection,
                          panel["preanalytic_sample_id"])


def _project_panel(
    connection: sqlite3.Connection, case_id: str, version: int, cutoff: str,
    selection: Sequence[tuple[str, str]], reference: str | None,
) -> dict:
    samples = {}
    results = {}
    for _, result_id in selection:
        result = _visible_lab_row(connection, "lab_results", result_id, case_id, version, cutoff)
        sample_id = result["sample_id"]
        sample = _visible_lab_row(connection, "lab_samples", sample_id, case_id, version, cutoff)
        samples[sample_id] = LabSample(sample["matrix"], sample["sample_date"], sample["sent_date"],
                                       sample["hair_segment_cm"])
        results[result_id] = LabResult(sample_id, result["analyte"], result["original_value"], result["original_unit"],
                                       result["validated"], json.loads(result["provenance_json"])["reference"])
    try:
        return project_lab_panel(selection, samples, results, preanalytic_sample_id=reference)
    except ContractError as error:
        raise ValidationError(error.code) from None
