"""Contrato de captura v0.2.0 para consumidores locales, sin persistencia."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TypedDict

from src.contracts import PRELAB, SCHEMA
from src.derived_features import EXPOSURE
from src.normative_engine import number, unit, validate_record

CAPTURE_SCHEMA = json.loads(Path(__file__).with_name("capture_schema.json").read_text(encoding="utf-8"))
RAW_FIELDS = tuple(CAPTURE_SCHEMA["fields"])
OPERATIONAL_FIELDS = tuple(CAPTURE_SCHEMA["existing_operational_fields"])
MISSING_STATES = frozenset(CAPTURE_SCHEMA["missing_states"])
GROUP_MEMBERS = {field["field_id"]: tuple(field["members"]) for field in RAW_FIELDS if "members" in field}
NLP_ALLOWED_FIELDS = frozenset(field["field_id"] for field in RAW_FIELDS if field["nlp_mode"] == "proposal")

_TYPES = {field["field_id"]: field["capture_type"] for field in (*RAW_FIELDS, *OPERATIONAL_FIELDS)}
_TYPES.update({key: "binary" for members in GROUP_MEMBERS.values() for key in members})
_TYPES.update({field["unit_field"]: "text" for field in OPERATIONAL_FIELDS if "unit_field" in field})
PRIVATE_FIELDS = frozenset(field["field_id"] for field in RAW_FIELDS if field["storage"] == "private")
MODEL_CONTEXT = (
    "fecha_notificacion", "fecha_inicio_exposicion", "fecha_cese_exposicion", "exposicion_activa",
    "clin_memoria", "clin_concentracion", "horas_quema_amalgama", "concentracion_mehg_pescado_ug_g",
)
NORMATIVE_CONTEXT = (
    "procedencia_zona_riesgo_hg", "manifestacion_clinica_compatible", "clin_eretismo",
    "exposicion_cronica_sistematica", "exposicion_dietetica_cronica", "ingesta_pescado_g_dia",
)
_TIME_UNITS = {
    "antecedente_exposicion_anterior_anos": "años",
    "tiempo_exposicion_horas_equiv": "h",
    "horas_quema_amalgama": "h",
}
_DIET_FREQUENCIES = {"frecuencia_consumo_pescado_dias", "EXT_32c_frecuencia_piscivoros_30d"}
_BURN_FREQUENCY = "EXT_27b_quema_amalgama_frecuencia"
_NOT_APPLICABLE = frozenset(EXPOSURE) | {"clin_memoria", "clin_concentracion"}
_CATEGORY_FIELDS = frozenset(SCHEMA["categorical"])

Scalar = str | int | float | bool | None
Magnitude = int | float



class CaptureValidation(TypedDict):
    errors: dict[str, str]
    backend_errors: dict[str, str]


def _iso_date(value: object, *, partial: bool) -> bool:
    if not isinstance(value, str):
        return False
    full = f"{value}-01" if partial and len(value) == 7 else value
    try:
        return date.fromisoformat(full).isoformat() == full
    except ValueError:
        return False


def _valid_type(field_id: str, value: object) -> bool:
    kind = _TYPES[field_id]
    match kind:
        case "binary":
            return type(value) is int and value in (0, 1)
        case "integer":
            return type(value) is int and (field_id != "numero_hijos" or value >= 0)
        case "number":
            return type(value) in (int, float) and number(value) is not None
        case "date" | "partial_date":
            return _iso_date(value, partial=kind == "partial_date")
        case "text" | "textarea" | "select" | "category" | "grouped":
            return isinstance(value, str) and bool(value.strip())
        case _:
            raise ValueError(f"Tipo de captura desconocido: {kind}")


def validate_capture(
    values: Mapping[str, object],
    field_status: Mapping[str, str],
    *,
    finalizing: bool = False,
    representations: Mapping[str, OriginalRepresentation] | None = None,
) -> CaptureValidation:
    """Revisa estructura y dominio sin mutar el borrador ni sustituir al motor v2.

    Los errores del backend se devuelven por separado para conservar el valor
    original fuera de dominio durante la edición.
    """
    errors = {}
    backend_input = {}
    for key in values.keys() | field_status.keys():
        value = values.get(key)
        status = field_status.get(key)
        if key not in _TYPES:
            errors[key] = "unknown_field"
        elif key in field_status and (not isinstance(status, str) or status not in MISSING_STATES):
            errors[key] = "invalid_status"
        elif (status == "observed") != (value is not None):
            errors[key] = "status_value_mismatch"
        elif value is not None and not _valid_type(key, value):
            errors[key] = "invalid_value"
        elif value is not None and key not in PRIVATE_FIELDS:
            backend_input[key] = value

    for key, representation in (representations or {}).items():
        if key in errors:
            continue
        try:
            resolved = _resolve_representation(key, representation, values, field_status)
        except ContractError as error:
            errors[key] = error.code
        else:
            backend_input.pop(key, None)
            if resolved["canonical_value"] is not None:
                backend_input[key] = resolved["canonical_value"]

    if finalizing:
        for field in RAW_FIELDS:
            key = field["field_id"]
            if field["required_to_finalize"] and values.get(key) is None:
                errors.setdefault(key, "required_to_finalize")

    return {"errors": errors, "backend_errors": validate_record(backend_input)["errores"]}


def clinical_values(values: Mapping[str, object], field_status: Mapping[str, str]) -> dict[str, object]:
    """Expone el literal de exclusión que consume derive() para los 30 síntomas."""
    return {
        field["field_id"]: "no aplica" if field_status.get(field["field_id"]) == "not_applicable"
        else values.get(field["field_id"])
        for field in RAW_FIELDS if field.get("allow_not_applicable")
    }


def exposure_indicators(values: Mapping[str, object]) -> dict[str, object]:
    """Proyecta los siete indicadores explícitos sin activar el fallback agrupado."""
    return {key: values.get(key) for members in GROUP_MEMBERS.values() for key in members}


class ContractError(ValueError):
    """Error contractual identificable sin incluir el valor original."""

    def __init__(self, code: str, field_id: str):
        self.code = code
        self.field_id = field_id
        super().__init__(f"{code}: {field_id}")


@dataclass(frozen=True)
class OriginalRepresentation:
    original_value: Magnitude
    original_unit: str
    provenance: str
    compatibility_basis: str | None = None


class CanonicalRepresentation(TypedDict):
    original_value: Magnitude
    original_unit: str
    canonical_value: Magnitude | None
    canonical_unit: str | None
    rule: str | None
    provenance: str
    compatibility_basis: str | None
    exclusion_reason: str | None


def canonical_representation(field_id: str, original: OriginalRepresentation) -> CanonicalRepresentation:
    """Conserva la magnitud e identifica la regla disponible para ese campo."""
    value, original_unit = original.original_value, original.original_unit
    if not _valid_type("edad", value) or value < 0:
        raise ContractError("invalid_magnitude", field_id)
    if not all(isinstance(item, str) and item.strip() for item in (original_unit, original.provenance)):
        raise ContractError("missing_representation_source", field_id)

    if original.compatibility_basis is not None and not isinstance(original.compatibility_basis, str):
        raise ContractError("invalid_compatibility_basis", field_id)
    target_unit = None
    rule = None
    canonical = None
    reason = None
    if field_id == "edad":
        target_unit = "años"
        if original_unit == "años":
            canonical, rule = value, "identity_years"
        elif original_unit == "meses":
            canonical, rule = value / 12, "months_div_12"
        elif original_unit == "días":
            canonical, rule = value / 365.25, "days_div_365_25_approx"
        else:
            reason = "unsupported_age_unit"
    elif field_id == _BURN_FREQUENCY:
        reason = "burn_period_unknown"
    elif field_id in _TIME_UNITS:
        target_unit = _TIME_UNITS[field_id]
        if original_unit == target_unit and original.compatibility_basis and original.compatibility_basis.strip():
            canonical, rule = value, "documented_canonical_duration"
        else:
            reason = "duration_compatibility_unverified"
    elif field_id in _DIET_FREQUENCIES:
        target_unit = "días/30"
        if original_unit == target_unit:
            canonical, rule = value, "identity_days_per_30"
        else:
            reason = "frequency_period_incompatible"
    else:
        raise ContractError("unsupported_representation", field_id)

    return {
        "original_value": value, "original_unit": original_unit, "canonical_value": canonical,
        "canonical_unit": target_unit if canonical is not None else None, "rule": rule,
        "provenance": original.provenance, "compatibility_basis": original.compatibility_basis,
        "exclusion_reason": reason,
    }



def _resolve_representation(
    field_id: str, original: OriginalRepresentation, values: Mapping[str, object],
    statuses: Mapping[str, str],
) -> CanonicalRepresentation:
    value = values.get(field_id)
    if (statuses.get(field_id) != "observed" or not _valid_type("edad", value)
            or value != original.original_value):
        raise ContractError("representation_mismatch", field_id)
    return canonical_representation(field_id, original)

def dietary_chronic_value(value: object) -> bool | None:
    """Adapta únicamente el campo que el motor compara con identidad booleana."""
    if value is None:
        return None
    if not _valid_type("exposicion_dietetica_cronica", value):
        raise ContractError("invalid_value", "exposicion_dietetica_cronica")
    return bool(value)


class PrelabProjection(TypedDict):
    model: dict[str, Scalar]
    normative: dict[str, Scalar]
    exclusions: dict[str, str]


def project_prelab(
    values: Mapping[str, Scalar],
    field_status: Mapping[str, str],
    *,
    vocabularies: Mapping[str, Sequence[str]],
    representations: Mapping[str, OriginalRepresentation] | None = None,
) -> PrelabProjection:
    """Devuelve entradas v2 permitidas y razones de exclusión por campo."""
    allowed = (*PRELAB, *MODEL_CONTEXT, *NORMATIVE_CONTEXT)
    original = representations or {}
    candidate = {key: values[key] for key in allowed if key in values}
    statuses = {key: field_status[key] for key in allowed if key in field_status}
    exclusions = {}

    for key, representation in original.items():
        if key not in allowed:
            raise ContractError("unsupported_representation", key)
        resolved = _resolve_representation(key, representation, candidate, statuses)
        reason = resolved["exclusion_reason"]
        if reason:
            exclusions[key] = reason
        else:
            candidate[key] = resolved["canonical_value"]

    # Validar antes de omitir entradas para que tipo, estado y ausencia sean explícitos.
    validation = validate_capture(candidate, statuses)
    if validation["errors"]:
        key, reason = next(iter(sorted(validation["errors"].items())))
        raise ContractError(reason, key)
    for key in (*_TIME_UNITS, _BURN_FREQUENCY):
        if candidate.get(key) is not None and key not in original:
            exclusions[key] = "burn_period_unknown" if key == _BURN_FREQUENCY else "duration_compatibility_unverified"
    for key in _CATEGORY_FIELDS:
        if candidate.get(key) is not None and candidate[key] not in vocabularies.get(key, ()):
            exclusions[key] = "unknown_category" if key in vocabularies else "vocabulary_unavailable"

    retained = {key: value for key, value in candidate.items() if key not in exclusions}
    exclusions.update({key: "backend_validation" for key in validate_record(retained)["errores"]})
    clinical = clinical_values(candidate, statuses)
    indicators = exposure_indicators(candidate)
    model = {key: candidate.get(key) for key in PRELAB}
    model.update({key: candidate[key] for key in MODEL_CONTEXT if key in candidate})
    model.update(clinical)
    model.update(indicators)
    model.update({key: "no aplica" for key in _NOT_APPLICABLE if statuses.get(key) == "not_applicable"})
    normative = {key: candidate[key] for key in NORMATIVE_CONTEXT if key in candidate}
    chronic = "exposicion_dietetica_cronica"
    if chronic in normative:
        normative[chronic] = dietary_chronic_value(normative[chronic])
    for key in exclusions:
        model.pop(key, None)
        normative.pop(key, None)
    return {"model": model, "normative": normative, "exclusions": exclusions}


@dataclass(frozen=True)
class LabSample:
    matrix: str
    sample_date: str | None = None
    sent_date: str | None = None
    hair_segment_cm: Magnitude | None = None


@dataclass(frozen=True)
class LabResult:
    sample_id: str
    analyte: str
    original_value: Magnitude | None
    original_unit: str | None
    validated: int | None
    provenance: str


_LAB_MATRICES = {
    "lab_hg_cabello_ug_g": "cabello",
    "lab_hg_orina_ug_g_cr": "orina",
    "lab_hg_sangre_ug_l": "sangre",
    "lab_hg_orina_ug_g": "orina",
    "lab_hg_cordon_ug_l": "cordon",
}
_LAB_UNITS = {field["field_id"]: field["unit"] for field in OPERATIONAL_FIELDS if "unit_field" in field}
_VALIDATION_FIELDS = {
    "lab_hg_sangre_ug_l": "laboratorio_sangre_validado",
    "lab_hg_orina_ug_g": "laboratorio_orina_validado",
}


def _validate_sample(sample: LabSample, lab_field: str) -> None:
    for sample_date in (sample.sample_date, sample.sent_date):
        if sample_date is not None and not _iso_date(sample_date, partial=False):
            raise ContractError("invalid_sample_date", lab_field)
    if sample.sample_date and sample.sent_date and sample.sent_date < sample.sample_date:
        raise ContractError("invalid_sample_chronology", lab_field)
    segment = sample.hair_segment_cm
    if segment is not None and (sample.matrix != "cabello" or not _valid_type("edad", segment) or segment < 0):
        raise ContractError("invalid_hair_segment", lab_field)


def project_lab_panel(
    selected: Sequence[tuple[str, str]],
    samples: Mapping[str, LabSample],
    results: Mapping[str, LabResult],
    *,
    preanalytic_sample_id: str | None = None,
) -> dict[str, Scalar]:
    """Proyecta resultados explícitos de un caso y una versión ya autorizados."""
    projected = {}
    used_results = set()
    model_sample_ids = set()
    for field_id, result_id in selected:
        if field_id not in _LAB_MATRICES:
            raise ContractError("unknown_lab_slot", field_id)
        if field_id in projected or result_id in used_results:
            raise ContractError("ambiguous_panel_selection", field_id)
        result = results.get(result_id)
        sample = samples.get(result.sample_id) if result else None
        if result is None or sample is None:
            raise ContractError("missing_lab_reference", field_id)
        if sample.matrix != _LAB_MATRICES[field_id] or result.analyte != "Hg":
            raise ContractError("incompatible_lab_sample_or_analyte", field_id)
        _validate_sample(sample, field_id)
        value, original_unit = result.original_value, result.original_unit
        expected_unit = _LAB_UNITS[field_id]
        if (value is not None or original_unit is not None) and unit(original_unit) != unit(expected_unit):
            raise ContractError("incompatible_lab_unit", field_id)
        if value is not None and (not _valid_type(field_id, value) or value < 0):
            raise ContractError("invalid_lab_value", field_id)
        validated = result.validated
        if validated is not None and (type(validated) is not int or validated not in (0, 1)):
            raise ContractError("invalid_lab_validation", field_id)
        if validated == 1 and value is None:
            raise ContractError("validated_result_missing_value", field_id)
        if not isinstance(result.provenance, str) or not result.provenance.strip():
            raise ContractError("missing_lab_provenance", field_id)

        projected[field_id] = value
        projected[f"{field_id}_unidad"] = expected_unit if original_unit is not None else None
        used_results.add(result_id)
        if value is not None and field_id in SCHEMA["lab_columns"]:
            model_sample_ids.add(result.sample_id)
        if field_id in _VALIDATION_FIELDS:
            projected[_VALIDATION_FIELDS[field_id]] = validated
        if field_id == "lab_hg_cabello_ug_g" and value is not None:
            projected["EXT_67d_longitud_segmento_cabello_cm"] = sample.hair_segment_cm

    if preanalytic_sample_id is not None:
        if preanalytic_sample_id not in model_sample_ids:
            raise ContractError("invalid_preanalytic_sample", "preanalytic_sample_id")
        reference = samples[preanalytic_sample_id]
        projected["fecha_toma_muestra"] = reference.sample_date
        projected["fecha_envio_lab"] = reference.sent_date
    return projected
