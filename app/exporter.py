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
from app.storage import CAPTURE_VERSION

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


TERRITORIAL_POLICY = "t07-v1"
TERRITORIAL_MIN_GROUP = 5


def export_territorial(report, *, format):
    """Exporta una fila por alcance, con supresión primaria y complementaria."""
    from datetime import date

    origin = _enum(report["origin"], ("scenario", "local"))
    scope = _enum(report["scope"], ("community", "facility"))
    if origin is None or scope is None:
        raise ValueError("Origen o alcance territorial inválido.")
    cutoff_date = date.fromisoformat(report["cutoff_date"]).isoformat()
    cluster, plan = report["clustering"], report["plan"]
    communities = cluster["communities"]
    total = cluster["georeferenced_demand"] + cluster["unlocated_demand"]
    if (type(total) is not int or total < TERRITORIAL_MIN_GROUP):
        raise ValueError("La exportación territorial exige al menos cinco notificaciones del alcance.")

    def pair(first, second):
        if any(type(value) is not int or value < 0 or 0 < value < TERRITORIAL_MIN_GROUP
               for value in (first, second)):
            return None, None
        return first, second

    georef, unlocated = pair(cluster["georeferenced_demand"], cluster["unlocated_demand"])
    assigned, unassigned = pair(plan["assigned"], plan["unassigned"]) if georef is not None else (None, None)
    # Los metadatos del plan se limitan a parámetros y totales. El kilometraje
    # se oculta cuando la cobertura está suprimida para no revelar una subparte.
    fleet = report["fleet"]
    settings = report["service"]
    version_min = min(row["version_min"] for row in communities)
    version_max = max(row["version_max"] for row in communities)
    row = {
        "politica_exportacion": TERRITORIAL_POLICY, "unidad_agregacion": "alcance",
        "origen": origin, "alcance": scope, "corte_utc": cutoff_date,
        "contrato_captura": CAPTURE_VERSION, "version_minima": _number(version_min), "version_maxima": _number(version_max),
        "procedencia_geografica": "escenario_ficticio" if origin == "scenario" else "captura_local_versionada",
        "notificaciones": total, "consultas_estimadas": total, "estimacion": "una_consulta_por_notificacion",
        "demanda_georreferenciada": georef, "demanda_no_georreferenciada": unlocated,
        "demanda_asignada": assigned, "demanda_no_asignada": unassigned,
        "distancia_geodesica_m": _number(plan["distance_m"]) if assigned is not None and plan["distance_kind"] == "haversine" else None,
        "brigadas": len(fleet), "capacidad_total": sum(v["capacity_patients"] for v in fleet),
        "eps_km": _number(cluster["eps_km"]), "min_samples": _number(cluster["min_samples"]),
        "limite_solver_s": _number(settings["time_limit_seconds"]),
        "servicio_min_por_consulta": _number(settings["service_minutes_per_patient"]),
        "cobertura_obligatoria": _flag(settings.get("require_all", False)), "solver": "ortools_cp_sat",
        "estado_solver": _enum(plan["solver_status"], ("OPTIMAL", "FEASIBLE", "INFEASIBLE", "UNKNOWN", "MODEL_INVALID")),
        "supresion": "pares_con_subgrupo_de_1_a_4_y_sus_complementos",
        "limitaciones": "datos_ficticios;distancia_geodesica;sin_evaluacion_del_riesgo_residual",
    }
    if format == "json":
        content = json.dumps({"territorio": row}, ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8")
        return ExportDocument(row, "territorio.json", "application/json", content)
    if format == "csv":
        buffer = io.StringIO(newline="")
        writer = csv.DictWriter(buffer, fieldnames=list(row))
        writer.writeheader()
        writer.writerow({key: spreadsheet_cell(value) for key, value in row.items()})
        return ExportDocument(row, "territorio.csv", "text/csv", buffer.getvalue().encode("utf-8"))
    raise ValueError("Formato de exportación desconocido.")
