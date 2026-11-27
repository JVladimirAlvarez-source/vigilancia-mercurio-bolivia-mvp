"""Exportaciones locales limitadas por listas positivas."""

import csv
import io
import json
import re
from dataclasses import dataclass
from math import isfinite
from string import hexdigits

from app.capture_contract import MISSING_STATES
from app.inference_adapter import OUTCOMES

POLICY = "t06-v1"
SOURCE = "registro_local_ficticio"
INDICATORS = ("antecedente_exposicion_hg", "consumo_pescado_rio")
NOTICE = (
    "Exportación de datos ficticios. Excluye identificadores directos, fechas y geografía; "
    "la combinación de atributos o su cruce con otras fuentes aún puede identificar registros. "
    "Exportar no equivale a notificar a una autoridad sanitaria."
)


@dataclass(frozen=True)
class ExportDocument:
    row: dict
    filename: str
    media_type: str
    content: bytes


def spreadsheet_cell(value):
    """Neutraliza texto interpretable como fórmula, incluso tras espacios o controles."""
    if isinstance(value, str):
        stripped = re.sub(r"^[\s\x00-\x1f\ufeff\u200b]+", "", value)
        if value.startswith(("\t", "\r", "\n")) or stripped.startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")):
            return "'" + value
    return value


def _number(value):
    return value if type(value) in (int, float) and isfinite(value) else None


def _flag(value):
    return value if type(value) is bool else None


def _enum(value, choices):
    return value if value in choices else None


def _row(kind, version, capture_version):
    return {"politica_exportacion": POLICY, "origen": SOURCE, "tipo_exportacion": kind,
            "version_ficha": version, "contrato_captura": capture_version}


def epidemiological_row(storage, case_id, version):
    if type(version) is not int or version < 1:
        raise ValueError("Seleccione una versión persistida.")
    case = storage.get_case(case_id, version)
    row = _row("epidemiologica", version, case["schema_version"])
    row["estado_registro"] = _enum(case["record_status"], ("draft", "validated", "archived"))
    for key in INDICATORS:
        value = case["values"].get(key)
        row[key] = value if type(value) is int and value in (0, 1) else None
        row[f"{key}_estado"] = _enum(case["field_status"].get(key), MISSING_STATES) or "not_recorded"
    return row


def experimental_row(storage, case_id, version, prediction_id):
    case = storage.get_case(case_id, version) if type(version) is int and version > 0 else None
    if case is None:
        raise ValueError("Seleccione una versión persistida.")
    prediction = storage.get_prediction(prediction_id)
    if (prediction["case_id"], prediction["case_version"]) != (case["case_id"], version):
        raise ValueError("La evaluación pertenece a otro caso o versión.")
    row = _row("experimental", version, case["schema_version"])
    manifest = prediction["manifest_sha256"]
    row["manifiesto_sha256"] = manifest if len(manifest) == 64 and all(c in hexdigits for c in manifest) else None
    result = prediction["result"]
    for target, (code, _) in OUTCOMES.items():
        risk = result.get("m1", {}).get(target, {})
        row[f"{code}_probabilidad_experimental"] = _number(risk.get("probabilidad"))
        row[f"{code}_umbral_decision"] = _number(risk.get("umbral"))
        row[f"{code}_alerta"] = _flag(risk.get("alerta_triaje"))
    profile = result.get("m3a", {})
    row["m3a_perfil"] = _number(profile.get("id"))
    row["m3a_distancia"] = _number(profile.get("distancia"))
    review = result.get("m3b", {})
    row["m3b_elegible"] = _flag(review.get("elegible"))
    row["m3b_puntaje"] = _number(review.get("puntaje")) if row["m3b_elegible"] else None
    row["m3b_revision"] = _flag(review.get("alerta_revision")) if row["m3b_elegible"] else None
    return row


def export_record(storage, case_id, version, *, format, prediction_id=None):
    """Consulta una versión explícita y exporta solo su ficha o evaluación seleccionada."""
    row = (epidemiological_row(storage, case_id, version) if prediction_id is None
           else experimental_row(storage, case_id, version, prediction_id))
    stem = row["tipo_exportacion"]
    if format == "json":
        content = json.dumps({"registro": row}, ensure_ascii=False, allow_nan=False, indent=2)
        return ExportDocument(row, f"{stem}.json", "application/json", content.encode("utf-8"))
    if format == "csv":
        buffer = io.StringIO(newline="")
        writer = csv.DictWriter(buffer, fieldnames=list(row))
        writer.writeheader()
        writer.writerow({k: spreadsheet_cell(v) for k, v in row.items()})
        return ExportDocument(row, f"{stem}.csv", "text/csv", buffer.getvalue().encode("utf-8"))
    raise ValueError("Formato de exportación desconocido.")
