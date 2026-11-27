"""Contratos de exportación local T06."""

import csv
import io
import json

import pytest

from app import app
from app.exporter import INDICATORS, OUTCOMES, export_record, spreadsheet_cell
from app.inference_adapter import evaluate_case
from app.storage import CaseDraft, Storage


@pytest.fixture
def export_case(tmp_path):
    store = Storage(tmp_path / "export.db")
    store.initialize_database()
    values = {
        "nombre_apellido": "MARCADOR_PIÍ",
        "ci": "000777",
        "telefono": "000888",
        "observaciones": "=HIPERVINCULO(1)",
        "firma": "FIRMA_PRIVADA",
        "cargo_notificador": "NOTIFICADOR_PRIVADO",
        "residencia_actual": "RESIDENCIA_PRIVADA",
        "establecimiento_salud": "GEO_IDENTIFICABLE",
        "fecha_notificacion": "2026-07-15",
        "ocupacion": "TEXTO_INDIRECTO",
        "antecedente_exposicion_hg": 0,
        "consumo_pescado_rio": None,
    }
    statuses = dict.fromkeys(values, "observed") | {"consumo_pescado_rio": "refused"}
    original = store.save_case(CaseDraft(values=values, field_status=statuses, private={
        "evidencia_nlp": "EVIDENCIA_PRIVADA", "transcripcion": "TRANSCRIPCION_PRIVADA",
    }), None)
    return store, original


def _contains_private(content, case_id):
    return any(value in content for value in (
        case_id, "MARCADOR_PIÍ", "000777", "000888", "HIPERVINCULO", "FIRMA_PRIVADA",
        "NOTIFICADOR_PRIVADO", "RESIDENCIA_PRIVADA", "GEO_IDENTIFICABLE", "2026-07-15",
        "TEXTO_INDIRECTO", "EVIDENCIA_PRIVADA", "TRANSCRIPCION_PRIVADA", "row_id", "y_mehg_",
        "y_hg_urinario_", "flag_anomalia_real", "escenario_latente", "patient_id",
    ))


def test_analytical_csv_and_json_allowlist_no_private_fields(export_case):
    store, case = export_case
    cid = case["case_id"]
    metadata = {"politica_exportacion", "origen", "tipo_exportacion", "version_ficha", "contrato_captura"}
    expected = metadata | {"estado_registro"} | set(INDICATORS) | {f"{key}_estado" for key in INDICATORS}
    store.save_case(CaseDraft(case_id=cid, values={"antecedente_exposicion_hg": 1},
                              field_status={"antecedente_exposicion_hg": "observed"}), 1)
    exported = export_record(store, cid, 1, format="json")
    content = exported.content.decode("utf-8")
    assert not _contains_private(content, cid)
    row = json.loads(content)["registro"]
    assert set(row) == expected and row["version_ficha"] == 1
    assert row["origen"] == "registro_local_ficticio" and row["contrato_captura"] == "0.2.0"
    assert row["antecedente_exposicion_hg"] == 0
    assert row["consumo_pescado_rio"] is None and row["consumo_pescado_rio_estado"] == "refused"
    csv_export = export_record(store, cid, 1, format="csv").content.decode("utf-8")
    rows = list(csv.DictReader(io.StringIO(csv_export)))
    assert len(rows) == 1 and set(rows[0]) == expected
    assert rows[0]["antecedente_exposicion_hg"] == "0" and rows[0]["consumo_pescado_rio"] == ""
    assert not _contains_private(csv_export, cid)
    assert store.get_case(cid, 1, include_private=True)["private"]["values"]["observaciones"] == "=HIPERVINCULO(1)"


def test_experimental_exports_real_snapshot_outputs_and_checks_binding(export_case):
    store, case = export_case
    cid = case["case_id"]
    result = evaluate_case(store, cid, 1, models_dir=app.MODELS)
    selection = result["prediction_id"]
    json_export = export_record(store, cid, 1, format="json", prediction_id=selection)
    csv_export = export_record(store, cid, 1, format="csv", prediction_id=selection)
    for document in (json_export, csv_export):
        assert not _contains_private(document.content.decode("utf-8"), cid)
        assert selection.encode() not in document.content
    assert json_export.row["m3b_puntaje"] is None
    assert json_export.row["manifiesto_sha256"] == result["manifest_sha256"]
    for target, (code, _) in OUTCOMES.items():
        assert json_export.row[f"{code}_probabilidad_experimental"] == result["result"]["m1"][target]["probabilidad"]
    another = store.save_case(CaseDraft(), None)["case_id"]
    with pytest.raises(ValueError, match="otro caso o versión"):
        export_record(store, another, 1, format="json", prediction_id=selection)
    for missing in (0, None, True):
        with pytest.raises(ValueError):
            export_record(store, cid, missing, format="csv")


@pytest.mark.parametrize("value", ["=1+2", "+SUM(1)", "-cmd", "@SUM(1)", "\ttexto",
                                   "\rtexto", " \ufeff @SUM(1)", "＝1"])
def test_spreadsheet_formula_and_control_protection(value):
    assert spreadsheet_cell(value) == "'" + value
    assert spreadsheet_cell(-1.5) == -1.5
    assert spreadsheet_cell("Bolivia · evaluación") == "Bolivia · evaluación"
