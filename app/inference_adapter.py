"""Evaluación de una versión local mediante el backend congelado."""

from datetime import UTC, datetime
from hashlib import sha256
from math import isclose, isfinite
from pathlib import Path

import numpy as np
import pandas as pd

from app.capture_contract import (
    MODEL_CONTEXT, NORMATIVE_CONTEXT, OriginalRepresentation, project_prelab, validate_capture,
)
from app.storage import CAPTURE_VERSION, snapshot_sha256
from src.contracts import PRELAB
from src.features_pipeline import transform_record
from src.inference import load_artifacts, predict_patient
from src.m1_representation import SHAP_GROUPS
from src.normative_engine import validate_record

OUTCOMES = {
    "y_mehg_cabello_epa": ("cabello_epa", "Cabello EPA ≥1 µg/g"),
    "y_mehg_cabello_bolivia": ("cabello_bolivia", "Cabello Bolivia ≥3 µg/g"),
    "y_mehg_cabello_5": ("cabello_5", "Cabello ≥5 µg/g"),
    "y_hg_urinario_hbm2": ("orina_hbm2", "Orina HBM-II ≥20 µg/g Cr"),
    "y_hg_urinario_guia537": ("orina_proxy_537", "Orina · proxy Guía 537 ≥50 µg/g Cr"),
}
TEMPORAL_LIMIT = (
    "Corte de los datos registrados para esta evaluación. "
    "La ausencia de un panel en la instantánea no demuestra que la evaluación fuera prospectiva."
)
PRELAB_KEYS = frozenset((*PRELAB, *MODEL_CONTEXT, *NORMATIVE_CONTEXT))
FISH_CONCENTRATION = "concentracion_mehg_pescado_ug_g"


class EvaluationError(ValueError):
    """Error de evaluación sin valores de la ficha."""


def _instant(value):
    try:
        instant = datetime.fromisoformat(value) if isinstance(value, str) else value
        if isinstance(instant, datetime) and instant.utcoffset() == UTC.utcoffset(None):
            return instant
    except ValueError:
        pass
    raise EvaluationError("Fecha de corte o procedencia temporal inválida.")


def _projection(storage, case_id, version, cutoff, vocabularies):
    if type(version) is not int or version < 1:
        raise EvaluationError("Seleccione una versión persistida.")
    row = storage.get_case(case_id, version)
    if row["schema_version"] != CAPTURE_VERSION:
        raise EvaluationError("Versión del contrato de captura incompatible.")
    if _instant(row["updated_at"]) > cutoff:
        raise EvaluationError("La versión de ficha es posterior al corte.")
    values = {k: v for k, v in row["values"].items() if k in PRELAB_KEYS}
    statuses = {k: v for k, v in row["field_status"].items() if k in PRELAB_KEYS}
    sources = {}
    if row["field_representations"]:
        private = storage.get_case(case_id, version, include_private=True)["private"]
        sources = private.get("field_representations", {})
    reps = {
        k: OriginalRepresentation(v["original_value"], v["original_unit"], **sources[k])
        for k, v in row["field_representations"].items() if k in PRELAB_KEYS
    }
    for key, source in row["field_provenance"].items():
        if key in PRELAB_KEYS and key in values and source.get("recorded_at") is not None:
            if _instant(source["recorded_at"]) > cutoff:
                raise EvaluationError(f"Hay información posterior al corte en {key}.")
    if values.get(FISH_CONCENTRATION) is not None:
        source = row["field_provenance"].get(FISH_CONCENTRATION, {})
        if not source.get("source") or not source.get("recorded_at"):
            raise EvaluationError("La concentración medida en pescado requiere procedencia y fecha documentadas.")
    validation = validate_capture(values, statuses, representations=reps)
    if validation["errors"]:
        raise EvaluationError("La estructura del prelaboratorio es inválida.")
    projected = project_prelab(values, statuses, vocabularies=vocabularies, representations=reps)
    semantics = {k: v for k, v in statuses.items() if k in projected["model"] or k in projected["normative"]}
    return row["case_id"], projected, validation["backend_errors"], semantics


def evaluate_case(storage, case_id, version, *, models_dir, panel_id=None, cutoff=None):
    """Evalúa y guarda una versión explícita. Storage comprueba de nuevo su instantánea."""
    now = datetime.now(UTC)
    cutoff = now if cutoff is None else _instant(cutoff)
    if cutoff > now:
        raise EvaluationError("El corte no puede estar en el futuro.")

    manifest_path = Path(models_dir) / "manifest.json"
    digest = sha256(manifest_path.read_bytes()).hexdigest()
    artifacts = load_artifacts(models_dir)
    if digest != sha256(manifest_path.read_bytes()).hexdigest():
        raise EvaluationError("El manifiesto cambió durante la carga.")
    vocabularies = artifacts["transformers"]["m1"]
    normalized_case_id, projected, warnings, semantics = _projection(storage, case_id, version, cutoff, vocabularies)
    snapshot = {"model": projected["model"], "normative": projected["normative"]}
    if panel_id is not None:
        # get_lab_panel reconstituye las selecciones mediante project_lab_panel.
        panel = storage.get_lab_panel(panel_id)
        if (panel["case_id"], panel["case_version"]) != (normalized_case_id, version):
            raise EvaluationError("El panel pertenece a otro caso o versión.")
        if _instant(panel["created_at"]) > cutoff:
            raise EvaluationError("El panel es posterior al corte.")
        panel_id = panel["panel_id"]
        snapshot["laboratory"] = panel["projection"]
    record = snapshot["model"] | snapshot["normative"] | snapshot.get("laboratory", {})
    validation = validate_record(record)
    if not validation["valido"]:
        raise EvaluationError("Panel o ficha incompatibles: " + ", ".join(validation["errores"]))

    input_digest = snapshot_sha256(snapshot)
    for previous in storage.list_predictions(case_id, version):
        if (previous["panel_id"], previous["input_sha256"], previous["manifest_sha256"]) == (
            panel_id, input_digest, digest
        ) and _instant(previous["created_at"]) == cutoff:
            existing = storage.get_prediction(previous["prediction_id"])
            if "trazabilidad_t06" in existing["result"]:
                return existing

    result = predict_patient(record, artifacts)
    result["trazabilidad_t06"] = {
        "contrato_captura": CAPTURE_VERSION,
        "alcance_temporal": TEMPORAL_LIMIT,
        "exclusiones": projected["exclusions"],
        "advertencias_captura": warnings,
        "faltantes_semanticos": {k: v for k, v in semantics.items() if v != "observed"},
        "shap": audit_shap(record, artifacts, result["m1"]),
    }
    prediction_id = storage.save_prediction(
        case_id, version, input_snapshot=snapshot, input_sha256=input_digest, manifest_sha256=digest,
        result=result, panel_id=panel_id, vocabularies=vocabularies, evaluated_at=cutoff,
    )
    return storage.get_prediction(prediction_id)


def _positive_shap(raw, width):
    if isinstance(raw, list) and len(raw) == 2 and np.shape(raw[1]) == (1, width):
        return np.asarray(raw[1])[0], 1
    array = np.asarray(raw)
    if array.shape == (1, width, 2):
        return array[0, :, 1], 1
    if array.shape == (1, width):
        return array[0], None
    raise ValueError("unexpected_shape")


def _check_explanation(model, explainer, frame, risk):
    if list(model.classes_) != [0, 1] or explainer.model_output != "raw":
        raise ValueError("unsupported_class_or_scale")
    raw = explainer.shap_values(frame, check_additivity=False)
    vector, positive = _positive_shap(raw, frame.shape[1])
    base = np.asarray(explainer.expected_value)
    if base.size == 1:
        offset = float(base.item())
    elif base.shape == (2,) and positive == 1:
        offset = float(base[positive])
    else:
        raise ValueError("unexpected_base")
    score = float(model.predict(frame, raw_score=True)[0])
    probability = float(model.predict_proba(frame)[0, 1])
    residual = abs(offset + float(vector.sum()) - score)
    if not (np.isfinite(vector).all() and isfinite(residual) and residual < 1e-6
            and isclose(float(np.exp(-np.logaddexp(0, -score))), probability, abs_tol=1e-9)
            and isclose(probability, risk["probabilidad_modelo_independiente"], abs_tol=1e-9)):
        raise ValueError("not_additive_for_positive_class")
    by_feature = dict(zip(frame.columns, vector, strict=True))
    groups = {}
    for name, contribution in by_feature.items():
        group = SHAP_GROUPS.get(name, name)
        groups[group] = groups.get(group, 0.0) + float(contribution)
    returned = risk["shap_por_grupo_log_odds"]
    if groups.keys() != returned.keys() or not all(
        isclose(v, returned[k], abs_tol=1e-9) for k, v in groups.items()
    ):
        raise ValueError("backend_group_mismatch")
    for factor in risk["factores_modelo_independiente"]:
        if not isclose(by_feature[factor["campo"]], factor["contribucion_log_odds"], abs_tol=1e-9):
            raise ValueError("backend_factor_mismatch")
    return {"verificada": True, "clase": 1, "escala": "log_odds",
            "forma": list(np.shape(raw)), "residuo_aditividad": residual}


def audit_shap(record, artifacts, risks):
    """Verifica el explicador contra su modelo independiente y su salida positiva."""
    features = transform_record(record, artifacts["transformers"])["m1"]
    checks = {}
    for target, model in artifacts["m1"].items():
        frame = pd.DataFrame([features], columns=model.feature_name_)
        try:
            checks[target] = _check_explanation(model, artifacts["explainers"][target], frame, risks[target])
        except (AttributeError, IndexError, KeyError, TypeError, ValueError):
            checks[target] = {"verificada": False}
    return checks
