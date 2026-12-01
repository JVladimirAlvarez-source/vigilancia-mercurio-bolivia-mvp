"""Validaciones de T01 con el contrato y los consumidores congelados."""

import json
from math import isnan

import pandas as pd
import pytest

from app.capture_contract import (
    CAPTURE_SCHEMA,
    MODEL_CONTEXT,
    NORMATIVE_CONTEXT,
    ContractError,
    LabResult,
    LabSample,
    OriginalRepresentation,
    PRIVATE_FIELDS,
    GROUP_MEMBERS,
    MISSING_STATES,
    NLP_ALLOWED_FIELDS,
    OPERATIONAL_FIELDS,
    RAW_FIELDS,
    canonical_representation,
    clinical_values,
    dietary_chronic_value,
    exposure_indicators,
    project_lab_panel,
    project_prelab,
    validate_capture,
)
from mercurio_mvp_v4.generate_synthetic_bolivia import FEATURES as GENERATOR_PRELAB
from src.contracts import CLINICAL, PRELAB, SCHEMA
from src.features_pipeline import transform_record
from src.inference import predict_patient
from src.normative_engine import EXPOSURE_TYPES, ROUTES, recommend_biomarker, validate_record


def observed(values):
    return dict.fromkeys(values, "observed")


def test_c01_order_counts_types_and_roles_match_frozen_contract():
    fields = [field["field_id"] for field in RAW_FIELDS]
    operations = [field["field_id"] for field in OPERATIONAL_FIELDS]
    direct = [field["field_id"] for field in RAW_FIELDS if field["model_roles"]["M1"] == "authorized_raw_input"]
    clinical = [field["field_id"] for field in RAW_FIELDS if field.get("allow_not_applicable")]

    assert fields == SCHEMA["raw_columns"]
    assert len(fields) == 82
    assert len([key for key in fields if key.startswith("EXT_")]) == 11
    assert len(operations) == 20
    assert len(set(fields + operations)) == 102
    assert clinical == CLINICAL and len(clinical) == 30
    assert GROUP_MEMBERS == {"via_exposicion": ROUTES, "tipo_exposicion": EXPOSURE_TYPES}
    assert PRELAB == GENERATOR_PRELAB and len(set(PRELAB)) == 63
    assert direct == [key for key in PRELAB if key in fields] and len(direct) == 56
    assert [key for key in PRELAB if key not in fields] == [*ROUTES, *EXPOSURE_TYPES]
    assert {field["field_id"] for field in RAW_FIELDS if field["capture_type"] == "binary"} | {
        *ROUTES, *EXPOSURE_TYPES,
    } == set(SCHEMA["binary"])
    assert {field["field_id"] for field in RAW_FIELDS if field["capture_type"] in {"date", "partial_date"}} == set(
        SCHEMA["dates"]
    )
    assert {field["field_id"]: field["backend_range"] for field in RAW_FIELDS if "backend_range" in field} == SCHEMA[
        "ranges"
    ]
    assert {field["field_id"]: field["unit"] for field in OPERATIONAL_FIELDS if field["field_id"] in SCHEMA[
        "lab_columns"
    ]} == SCHEMA["lab_units"]
    assert CAPTURE_SCHEMA["backend_contract_version"] == 2


def test_c02_registry_assigns_one_owner_per_field_and_exact_nlp_allowlist():
    assert all(field["section"] and field["label"] and field["storage"] for field in RAW_FIELDS)
    assert NLP_ALLOWED_FIELDS == {*CLINICAL, "edad", "embarazo_actual", "lactancia_actual", "consumo_pescado_rio"}
    assert len(NLP_ALLOWED_FIELDS) == 34
    assert all(field["nlp_mode"] == "disabled" for field in OPERATIONAL_FIELDS)
    private = {field["field_id"] for field in RAW_FIELDS if field["storage"] == "private"}
    assert not private.intersection(PRELAB)
    assert not private.intersection(NLP_ALLOWED_FIELDS)


def test_c03_clinical_zero_missing_and_not_applicable_round_trip(artifacts):
    assert MISSING_STATES == {"observed", "unknown", "not_recorded", "not_evaluated", "not_applicable", "pending", "refused"}
    values = {"clin_35_nauseas": 0, "clin_36_vomito": None, "clin_37_disfagia": 1}
    status = observed({"clin_35_nauseas", "clin_37_disfagia"}) | {"clin_36_vomito": "not_applicable"}
    restored = json.loads(json.dumps({"values": values, "status": status}, allow_nan=False))

    assert validate_capture(restored["values"], restored["status"]) == {"errors": {}, "backend_errors": {}}
    clinical = clinical_values(restored["values"], restored["status"])
    assert clinical["clin_35_nauseas"] == 0
    assert clinical["clin_36_vomito"] == "no aplica"
    assert clinical["clin_38_gingivitis"] is None
    vector = transform_record(clinical, artifacts["transformers"])["m1"]
    assert vector["conteo_sintomas_no_evaluados"] == 27
    assert vector["proporcion_sintomas_evaluados"] == 2 / 29
    assert validate_capture({"clin_35_nauseas": 0}, {"clin_35_nauseas": "unknown"})["errors"] == {
        "clin_35_nauseas": "status_value_mismatch"
    }


def test_c04_partial_exposure_keeps_unknown_indicators_and_original_group():
    original = {"via_exposicion": "No especificado", "tipo_exposicion": "Otra", "via_respiratoria": 1,
                "tipo_ambiental": 0}
    projected = exposure_indicators(original)
    output = transform_record(projected, None)["m1"]

    assert set(projected) == set(ROUTES + EXPOSURE_TYPES)
    assert output["via_respiratoria"] == 1
    assert output["tipo_ambiental"] == 0
    assert isnan(output["via_dermica"])
    assert isnan(output["tipo_ocupacional"])
    assert original["via_exposicion"] == "No especificado"
    assert original["tipo_exposicion"] == "Otra"


def test_c05_partial_date_and_original_out_of_domain_value_preserved(artifacts):
    values = {"fecha_notificacion": "2026-07-15", "fecha_exposicion": "2026-06", "edad": 121}
    result = validate_capture(values, observed(values))

    assert not result["errors"]
    assert set(result["backend_errors"]) == {"edad"}
    assert values["fecha_exposicion"] == "2026-06"
    assert values["edad"] == 121
    vector = transform_record(values, artifacts["transformers"])["m1"]
    assert isnan(vector["fecha_exposicion"])
    assert vector["recencia_50d_min"] < vector["recencia_50d_max"]


def test_c06_reports_invalid_date_frequency_and_unit_with_originals_intact():
    values = {"fecha_notificacion": "2026-07-15", "fecha_exposicion": "2026-02-30",
              "frecuencia_consumo_pescado_dias": 4, "EXT_32c_frecuencia_piscivoros_30d": 6,
              "lab_hg_orina_ug_g": 0, "lab_hg_orina_ug_g_unidad": "ug/g Cr"}
    original = dict(values)
    validation = validate_capture(values, observed(values), finalizing=True)

    assert validation["errors"] == {"fecha_exposicion": "invalid_value"}
    assert set(validation["backend_errors"]) == {"EXT_32c_frecuencia_piscivoros_30d", "lab_hg_orina_ug_g"}
    assert values == original


def test_c07_notification_date_only_required_at_finalization_and_identity_is_text():
    empty = {"errors": {}, "backend_errors": {}}
    draft = {"ci": "001234", "telefono": "0000123"}

    assert validate_capture(draft, observed(draft)) == empty
    assert validate_capture(draft, observed(draft), finalizing=True)["errors"] == {
        "fecha_notificacion": "required_to_finalize"
    }
    assert draft == {"ci": "001234", "telefono": "0000123"}
    finalized = {"fecha_notificacion": "2026-07-15"}
    assert validate_capture(finalized, observed(finalized), finalizing=True) == empty


def test_t01r_c02_registry_includes_all_legacy_clinical_fields():
    symptoms = [field["field_id"] for field in RAW_FIELDS if field.get("allow_not_applicable")]
    assert symptoms == CLINICAL
    assert symptoms.count("clin_60_polineuropatia_periferica") == 1


def test_t01r_c03_prelab_uses_only_explicit_indicators_and_preserves_nonapplicability(artifacts):
    values = {"via_exposicion": "via_respiratoria", "tipo_exposicion": "No especificado",
              "via_respiratoria": 1, "via_dermica": None, "via_oral": None, "tipo_ambiental": 0}
    status = observed({key for key, value in values.items() if value is not None})
    status.update(via_dermica="not_applicable", via_oral="not_evaluated", tipo_ocupacional="unknown")

    projection = project_prelab(values, status, vocabularies=artifacts["transformers"]["m1"])
    assert list(projection["model"]) == PRELAB
    assert projection["model"]["via_dermica"] == "no aplica"
    vector = transform_record(projection["model"], artifacts["transformers"])["m1"]
    assert vector["via_respiratoria"] == 1
    assert vector["tipo_ambiental"] == 0
    assert isnan(vector["via_oral"]) and isnan(vector["via_dermica"]) and isnan(vector["tipo_ocupacional"])
    assert vector["conteo_desconoce_exposicion"] == 7
    assert values["via_exposicion"] == "via_respiratoria" and values["tipo_exposicion"] == "No especificado"


@pytest.mark.parametrize(("value", "frequency", "converted", "matrices"), [
    (1, 0, True, ["Cabello"]), (0, 3, False, []), (None, 3, None, ["Cabello"]), (None, 0, None, []),
])
def test_t01r_c04_dietary_chronic_boolean_adapter(value, frequency, converted, matrices):
    values = {"consumo_pescado_rio": 1, "exposicion_dietetica_cronica": value, "frecuencia_consumo_pescado_dias": frequency}
    statuses = observed(values) | ({"exposicion_dietetica_cronica": "unknown"} if value is None else {})
    projected = project_prelab(values, statuses, vocabularies={})
    assert "exposicion_dietetica_cronica" not in projected["model"]
    assert projected["normative"]["exposicion_dietetica_cronica"] is converted
    assert type(projected["model"]["consumo_pescado_rio"]) is int
    assert recommend_biomarker(projected["model"] | projected["normative"])["matrices"] == matrices


@pytest.mark.parametrize("value", [2, -1, True, "1", 0.0])
def test_t01r_c04_rejects_untyped_or_nonbinary_values(value):
    with pytest.raises(ContractError, match="invalid_value: exposicion_dietetica_cronica"):
        dietary_chronic_value(value)
    with pytest.raises(ContractError, match="invalid_value: exposicion_dietetica_cronica"):
        project_prelab({"exposicion_dietetica_cronica": value}, {"exposicion_dietetica_cronica": "observed"},
                       vocabularies={})


@pytest.mark.parametrize(("magnitude", "source_unit", "expected", "rule"), [
    (6, "meses", 0.5, "months_div_12"),
    (180, "días", 180 / 365.25, "days_div_365_25_approx"),
])
def test_t01r_c05_preserves_infant_age_in_months_and_days(artifacts, magnitude, source_unit, expected, rule):
    representation = OriginalRepresentation(magnitude, source_unit, "fixture:edad")
    metadata = canonical_representation("edad", representation)
    assert metadata["original_value"] == magnitude
    assert metadata["original_unit"] == source_unit and metadata["canonical_unit"] == "años"
    assert metadata["rule"] == rule and metadata["provenance"] == "fixture:edad"
    assert metadata["canonical_value"] == expected and metadata["exclusion_reason"] is None
    values = {"edad": magnitude, "fecha_notificacion": "2026-07-15", "fecha_exposicion": "2026-06"}
    reps = {"edad": representation}
    assert validate_capture(values, observed(values), representations=reps) == {"errors": {}, "backend_errors": {}}
    projection = project_prelab(values, observed(values), representations=reps, vocabularies={})
    assert projection["model"]["edad"] == expected and values["edad"] == magnitude
    assert projection["model"]["fecha_exposicion"] == "2026-06"
    vector = transform_record(projection["model"], artifacts["transformers"])["m1"]
    assert vector["edad"] == expected > 0
    assert isnan(vector["fecha_exposicion"])
    assert vector["recencia_50d_min"] < vector["recencia_50d_max"]


def test_t01r_c05_normalizes_before_range_checks_and_rejects_mismatched_provenance_shape():
    values = {"edad": 1500}
    reps = {"edad": OriginalRepresentation(1500, "meses", "fixture:edad")}
    assert set(validate_capture(values, observed(values), representations=reps)["backend_errors"]) == {"edad"}
    projection = project_prelab(values, observed(values), representations=reps, vocabularies={})
    assert "edad" not in projection["model"] and projection["exclusions"]["edad"] == "backend_validation"
    mismatch = {"edad": OriginalRepresentation(1499, "meses", "fixture:edad")}
    assert validate_capture(values, observed(values), representations=mismatch)["errors"] == {
        "edad": "representation_mismatch",
    }


def test_t01r_c05_preserves_unverified_frequency_and_duration_outside_projection(artifacts):
    values = {"EXT_27b_quema_amalgama_frecuencia": 3, "tiempo_exposicion_horas_equiv": 2,
              "frecuencia_consumo_pescado_dias": 4, "horas_quema_amalgama": 1}
    metadata = {
        "EXT_27b_quema_amalgama_frecuencia": OriginalRepresentation(3, "eventos/semana", "fixture:relato"),
        "tiempo_exposicion_horas_equiv": OriginalRepresentation(2, "meses", "fixture:relato"),
        "frecuencia_consumo_pescado_dias": OriginalRepresentation(4, "días/semana", "fixture:relato"),
        "horas_quema_amalgama": OriginalRepresentation(1, "h", "fixture:medición", "fixture:horas documentadas"),
    }
    projected = project_prelab(values, observed(values), representations=metadata, vocabularies={})
    assert projected["exclusions"] == {
        "EXT_27b_quema_amalgama_frecuencia": "burn_period_unknown",
        "tiempo_exposicion_horas_equiv": "duration_compatibility_unverified",
        "frecuencia_consumo_pescado_dias": "frequency_period_incompatible",
    }
    for field_id in projected["exclusions"]:
        rep = canonical_representation(field_id, metadata[field_id])
        assert field_id not in projected["model"] and rep["canonical_value"] is None
        assert rep["original_value"] == values[field_id]
    vector = transform_record(projected["model"], artifacts["transformers"])["m1"]
    assert isnan(vector["EXT_27b_quema_amalgama_frecuencia"])
    assert isnan(vector["tiempo_exposicion_horas_equiv"])
    assert vector["horas_quema_amalgama"] == 1
    without_metadata = project_prelab(values, observed(values), vocabularies={})
    assert without_metadata["exclusions"]["EXT_27b_quema_amalgama_frecuencia"] == "burn_period_unknown"
    assert without_metadata["exclusions"]["tiempo_exposicion_horas_equiv"] == "duration_compatibility_unverified"


@pytest.fixture
def panel_fixture():
    samples = {
        "hair": LabSample("cabello", "2026-07-10", "2026-07-13", 2.0),
        "other_hair": LabSample("cabello", "2026-07-11", "2026-07-14", 1.5),
        "urine": LabSample("orina", "2026-07-10", "2026-07-12"),
        "blood": LabSample("sangre"),
        "cord": LabSample("cordon"),
    }
    results = {
        "zero": LabResult("hair", "Hg", 0, "µg/g", 1, "fixture:hair"),
        "missing": LabResult("hair", "Hg", None, None, None, "fixture:hair"),
        "later": LabResult("other_hair", "Hg", 3, "ug/g", 1, "fixture:hair2"),
        "urine_mass": LabResult("urine", "Hg", 60, "ug/g", 1, "fixture:urine"),
        "urine_cr": LabResult("urine", "Hg", 80, "ug/g Cr", 0, "fixture:urine"),
        "blood": LabResult("blood", "Hg", 25, "ug/L", 1, "fixture:blood"),
        "cord": LabResult("cord", "Hg", 6, "ug/L", None, "fixture:cord"),
    }
    return samples, results


def test_t01r_c06_panel_requires_explicit_results_and_rejects_ambiguous_or_incompatible_selection(panel_fixture):
    samples, results = panel_fixture
    hair = "lab_hg_cabello_ug_g"
    assert project_lab_panel([], samples, results) == {}
    assert project_lab_panel([(hair, "zero")], samples, results)[hair] == 0
    with pytest.raises(ContractError, match="ambiguous_panel_selection"):
        project_lab_panel([(hair, "zero"), (hair, "later")], samples, results)
    with pytest.raises(ContractError, match="incompatible_lab_unit"):
        project_lab_panel([("lab_hg_orina_ug_g_cr", "urine_mass")], samples, results)
    with pytest.raises(ContractError, match="incompatible_lab_sample_or_analyte"):
        project_lab_panel([("lab_hg_sangre_ug_l", "cord")], samples, results)
    with pytest.raises(ContractError, match="missing_lab_reference"):
        project_lab_panel([(hair, "unknown")], samples, results)


def test_t01r_c06_cord_zero_null_and_explicit_sample_metadata(panel_fixture, artifacts):
    samples, results = panel_fixture
    hair = "lab_hg_cabello_ug_g"
    cord = "lab_hg_cordon_ug_l"
    panel = project_lab_panel([(hair, "zero"), (cord, "cord")], samples, results, preanalytic_sample_id="hair")
    assert panel[hair] == 0 and panel[f"{hair}_unidad"] == "ug/g"
    assert panel[cord] == 6 and results["zero"].original_unit == "µg/g"
    assert panel["EXT_67d_longitud_segmento_cabello_cm"] == 2
    assert panel["fecha_toma_muestra"] == samples["hair"].sample_date
    assert panel["fecha_envio_lab"] == samples["hair"].sent_date
    assert "tipo_muestra" not in panel and "EXT_67b_concentracion_hg_resultado" not in panel
    assert validate_record(panel)["valido"]
    assert transform_record(panel, artifacts["transformers"])["m3b"] is not None
    empty = project_lab_panel([(hair, "missing"), (cord, "cord")], samples, results)
    assert empty[hair] is None and empty[cord] == 6 and "fecha_toma_muestra" not in empty
    assert validate_record(empty)["valido"]
    assert transform_record(empty, artifacts["transformers"])["m3b"] is None
    with pytest.raises(ContractError, match="invalid_preanalytic_sample"):
        project_lab_panel([(cord, "cord")], samples, results, preanalytic_sample_id="cord")


def test_t01r_c07_matches_five_frozen_vocabularies_and_preserves_unrecognized_input(artifacts, tables):
    vocab = artifacts["transformers"]["m1"]
    occupation = ["Agricultura", "Comercio", "Estudiante", "Hogar", "Mineria", "Otros", "Pesca"]
    assert vocab == {
        "sexo": ["F", "M"], "ocupacion": occupation, "ocupacion_momento_exposicion": occupation,
        "lugar_probable_exposicion": ["Alimentacion", "Mineria", "No identificado"],
        "tipo_parentesco": ["Madre", "Otro", "Padre", "Pareja"],
    }
    values = {"ocupacion": "Minería", "ocupacion_momento_exposicion": "Mineria", "captado_en": "Consulta externa"}
    projected = project_prelab(values, observed(values), vocabularies=vocab)
    assert projected["exclusions"] == {"ocupacion": "unknown_category"}
    assert "captado_en" not in projected["model"]
    vector = transform_record(projected["model"], artifacts["transformers"])["m1"]
    assert isnan(vector["ocupacion"])
    assert vector["ocupacion_momento_exposicion"] == occupation.index("Mineria")
    definition = next(field for field in RAW_FIELDS if field["field_id"] == "captado_en")
    assert definition["verified_cohort_display_values"]["Consulta externa"] == "Consulta Externa"
    assert set(definition["verified_cohort_display_values"].values()) == set(tables["raw"]["captado_en"].dropna())
    assert values["ocupacion"] == "Minería" and values["captado_en"] == "Consulta externa"


def test_t01r_m1_invariant_for_laboratory_and_private_changes(artifacts, panel_fixture):
    samples, results = panel_fixture
    before = {"edad": 32, "sexo": "F", "consumo_pescado_rio": 1, "antecedente_exposicion_hg": 1,
              "manifestacion_clinica_compatible": 1}
    private = dict.fromkeys(PRIVATE_FIELDS, "MARCADOR_FICTICIO_RESTRINGIDO")
    assert "cargo_notificador" in private
    after = before | private | {"lab_hg_sangre_ug_l": 25, "row_id": 1, "geo_latitude": -10,
                                "transcripcion": "MARCADOR_FICTICIO_RESTRINGIDO"}
    vocab = artifacts["transformers"]["m1"]
    pre = project_prelab(before, observed(before), vocabularies=vocab)
    post = project_prelab(after, observed(after), vocabularies=vocab)
    assert post == pre
    assert set(pre["model"]) <= set(PRELAB) | set(MODEL_CONTEXT)
    assert set(pre["normative"]) <= set(NORMATIVE_CONTEXT)
    assert "MARCADOR_FICTICIO_RESTRINGIDO" not in json.dumps(pre, allow_nan=False)
    lab = project_lab_panel([("lab_hg_orina_ug_g", "urine_mass"), ("lab_hg_orina_ug_g_cr", "urine_cr"),
                             ("lab_hg_sangre_ug_l", "blood")], samples, results)
    assert lab["laboratorio_orina_validado"] == 1 and lab["lab_hg_orina_ug_g_cr"] == 80
    raw_before = pre["model"] | pre["normative"]
    raw_after = post["model"] | post["normative"] | lab
    vector_before = transform_record(raw_before, artifacts["transformers"])["m1"]
    vector_after = transform_record(raw_after, artifacts["transformers"])["m1"]
    pd.testing.assert_series_equal(pd.Series(vector_before), pd.Series(vector_after))
    prediction_before = predict_patient(raw_before, artifacts)
    prediction_after = predict_patient(raw_after, artifacts)
    assert prediction_before["m1"] == prediction_after["m1"]
    assert not prediction_before["m3b"]["elegible"] and prediction_after["m3b"]["elegible"]
    assert prediction_before["normativo"]["caso"]["clasificacion"] == "Probable"
    assert prediction_after["normativo"]["caso"]["clasificacion"] == "Confirmado"
