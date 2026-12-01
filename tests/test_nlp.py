"""Aceptación RF03 y evaluación funcional ficticia separada de N01–N17."""

from collections import Counter
import json
import os
from pathlib import Path
from uuid import UUID

import pytest

from app.capture_contract import CAPTURE_SCHEMA, NLP_ALLOWED_FIELDS
from app.nlp_engine import NLPError, extract_entities, review_proposals
from src.contracts import CLINICAL

NAUSEA = "clin_35_nauseas"
VOMIT = "clin_36_vomito"
COUGH = "clin_64_tos"


def extract(text):
    return extract_entities(text, CAPTURE_SCHEMA, "nlp_text")


@pytest.mark.parametrize("text, expected", [
    ("Paciente de 28 años, embarazada. Presenta náuseas.", {"edad": 28, "embarazo_actual": 1, NAUSEA: 1}),
    ("Niega náuseas y vómito.", {NAUSEA: 0, VOMIT: 0}),
    ("Niega náuseas, pero presenta tos.", {NAUSEA: 0, COUGH: 1}),
    ("Posible ataxia.", {"clin_59_ataxia": None}),
    ("Su madre presenta temblor distal.", {"clin_62_temblor_distal": None}),
    ("Tuvo gingivitis hace años.", {"clin_38_gingivitis": None}),
    ("Niega tos. Presenta tos.", {COUGH: None}),
    ("Trabaja en minería. Cefalea.", {}),
    ("Consume pescado de río cuatro días por semana.", {"consumo_pescado_rio": 1}),
    ("Paciente de 8 meses.", {"edad": None}),
    ("Paciente sin náuseas.", {NAUSEA: 0}),
    ("Madre de 30 años, paciente de 7 años.", {"edad": 7}),
])
def test_n01_to_n12(text, expected):
    assert {p["field_id"]: p["proposed_value"] for p in extract(text)} == expected


@pytest.mark.parametrize("field", [f for f in CAPTURE_SCHEMA["fields"] if f["nlp_mode"] == "proposal"],
                         ids=lambda field: field["field_id"])
def test_canonical_aliases_and_offsets(field):
    alias = field["nlp_aliases"][0]
    key = field["field_id"]
    before = {"edad": "Paciente de 27 ", "lactancia_actual": "Paciente en ",
              "consumo_pescado_rio": "No consume "}.get(key, "Paciente presenta ")
    text = f"📋 {before}{alias.upper()}."
    proposal, = extract(text)
    assert proposal["field_id"] == key
    assert proposal["review_status"] == "pending"
    assert UUID(proposal["proposal_id"])
    assert text[proposal["span_start"]:proposal["span_end"]] == proposal["evidence"]
    assert alias.upper() in proposal["evidence"]
    assert "confidence" not in proposal


def test_n13_n15_n16_validation_and_allowlist(monkeypatch):
    from app import nlp_engine

    assert NLP_ALLOWED_FIELDS == set(CLINICAL) | {"edad", "embarazo_actual", "lactancia_actual", "consumo_pescado_rio"}
    for text, code in (("  ", "EMPTY_TEXT"), ("a" * 4001, "INPUT_TOO_LONG")):
        with pytest.raises(NLPError, match=code):
            extract(text)
    assert not extract("Tostadora, metatos, 131 años de edad. Paciente de 10–12 años. Pescado de río.")
    assert not extract("Paciente de 3 años y 6 meses. Paciente de 4 años a 5 años de edad.")
    assert extract("Paciente de 7 an\u0303os.")[0]["proposed_value"] == 7
    assert extract("Marcar tos.")[0]["assertion"] == "uncertain"
    assert not extract("Identificación 111. Exposición confirmada, minería, trata el cuadro y guarda la ficha.")
    text = "📒 na\u0301useas; paciente presenta opresión o ardor torácico"
    first, second = extract(text)
    assert first["span_start"] == 2
    assert first["evidence"] == "na\u0301useas"
    assert second["evidence"] == "opresión o ardor torácico"
    monkeypatch.setattr(nlp_engine, "_patterns", lambda: (_ for _ in ()).throw(ImportError("privado")))
    with pytest.raises(NLPError, match="^MODEL_MISSING$"):
        extract("tos")


def test_context_coordination_duplicates_and_scope():
    text = "Niega náuseas, vómitos ni tos, pero presenta tos. Su hija tiene ataxia. ¿Tiene disfagia?"
    proposals = extract(text)
    assert [(p["field_id"], p["assertion"], p["experiencer"]) for p in proposals] == [
        (NAUSEA, "negated", "patient"), (VOMIT, "negated", "patient"), (COUGH, "conflict", "patient"),
        (COUGH, "conflict", "patient"), ("clin_59_ataxia", "affirmed", "other"),
        ("clin_37_disfagia", "uncertain", "unknown"),
    ]
    repeated, = extract("Presenta tos. El paciente refiere tos.")
    assert repeated["additional_evidence"][0]["evidence"] == "tos"
    assert extract("Si presenta tos, evaluar disnea.")[1]["proposed_value"] is None


def test_n14_n17_review_conflict_correction_units_and_reject():
    proposals = extract("Paciente de 8 meses, niega náuseas y presenta tos. Posible ataxia.")
    infant, nausea, cough, ataxia = proposals
    assert infant["representation"]["canonical_value"] == pytest.approx(8 / 12)
    baseline = {"case_id": "A", "version": 2, "values": {NAUSEA: 1, VOMIT: 0},
                "field_status": {NAUSEA: "observed", VOMIT: "observed"}}

    def review(actions, version=2, current=None):
        return review_proposals(proposals, {item["proposal_id"]: action for item, action in actions},
                                current or baseline, version)

    accept = {"action": "accept"}
    correct = {"action": "correct", "value": 8, "unit": "meses"}
    assert review([(nausea, accept), (cough, accept)])["values"] == {}
    assert review([(nausea, accept)])["conflicts"] == {nausea["proposal_id"]: "replace_confirmation_required"}
    assert review([(infant, accept)])["conflicts"]
    assert review([(infant, correct | {"unit": None})])["conflicts"]
    assert review([(ataxia, accept)])["conflicts"]
    assert review_proposals([cough, cough], {}, baseline, 2)["conflicts"] == {"batch": "invalid_decisions"}
    assert review([(cough, accept)], version=1)["conflicts"] == {"batch": "version_conflict"}
    result = review([(infant, correct), (nausea, accept | {"replace": True}), (cough, {"action": "reject"})])
    assert result["values"] == {"edad": 8, NAUSEA: 0}
    assert result["representations"]["edad"].original_unit == "meses"
    assert result["field_provenance"][NAUSEA]["source"] == "nlp_text"
    assert baseline["values"] == {NAUSEA: 1, VOMIT: 0}
    assert result["review_status"][cough["proposal_id"]] == "rejected"
    assert review_proposals([nausea | {"case_id": "B"}], {}, baseline, 2)["conflicts"]


def _metrics(tp, fp, fn):
    return {
        "tp": tp, "fp": fp, "fn": fn, "precision_denominator": tp + fp, "recall_denominator": tp + fn,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "f1": 2 * tp / (2 * tp + fp + fn) if tp + fp + fn else None,
    }


def test_functional_corpus():
    corpus = json.loads((Path(__file__).parent / "fixtures/nlp/evaluation.json").read_text(encoding="utf-8"))
    tp, fp, fn = Counter(), Counter(), Counter()
    mismatches = 0
    for row in corpus:
        expected = Counter(map(tuple, row["expected"]))
        actual = Counter(tuple(p[key] for key in ("field_id", "proposed_value", "assertion", "temporality",
                                                  "experiencer")) for p in extract(row["text"]))
        for items, counts in ((actual & expected, tp), (actual - expected, fp), (expected - actual, fn)):
            for item, count in items.items():
                counts[item[0]] += count
        wrong = {item[0] for item in (actual - expected)}
        mismatches += len(wrong & {item[0] for item in (expected - actual)})
    metrics = {
        "method": "functional_same_rule_development", "notes": len(corpus), "context_mismatches": mismatches,
        "micro": _metrics(tp.total(), fp.total(), fn.total()),
        "fields": {key: _metrics(tp[key], fp[key], fn[key]) for key in sorted(NLP_ALLOWED_FIELDS)},
    }
    if output := os.environ.get("T04_METRICS_PATH"):
        Path(output).write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    # Casos ambiguos o construcciones no cubiertas cuentan en la métrica, pero
    # este conjunto también vigila degradaciones frente al perfil publicado.
    assert sum(bool(row["expected"]) for row in corpus) >= 10
    assert tp.total() >= 14
    assert mismatches == 0
