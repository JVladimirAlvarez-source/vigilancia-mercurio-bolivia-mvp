"""Propuestas determinísticas en memoria sobre la lista positiva de captura."""

import json
import re
import unicodedata
from collections import Counter
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from uuid import NAMESPACE_OID, uuid5

from app.capture_contract import (
    NLP_ALLOWED_FIELDS, OriginalRepresentation, canonical_representation, validate_capture,
)


class NLPError(ValueError):
    """Código apto para la interfaz sin incluir texto ni evidencia."""


def _fold(text):
    return "".join(char for char in unicodedata.normalize("NFD", text.casefold())
                   if not unicodedata.combining(char))


@lru_cache(maxsize=1)
def _configuration():
    config = json.loads(Path(__file__).with_name("nlp_patterns.json").read_text(encoding="utf-8"))
    if set(config["aliases"]) - NLP_ALLOWED_FIELDS:
        raise NLPError("PATTERNS_INVALID")
    return config, {k: re.compile(v, re.I) for k, v in config["context"].items()}


def _patterns():
    from spacy import blank
    from spacy.matcher import PhraseMatcher
    from spacy.tokens import Doc

    pipeline = blank("es")

    def tokenize(text):
        # NLP en español conserva segmentos Unicode. La copia plegada mantiene
        # una correspondencia uno a uno con los tokens y offsets originales.
        original = pipeline.make_doc(text)
        return original, Doc(pipeline.vocab, words=[_fold(token.text) or token.text for token in original])

    return tokenize, PhraseMatcher


def _matcher(schema, config, tokenize, phrase_matcher, vocab):
    fields = {f["field_id"]: f for f in schema["fields"] if f["nlp_mode"] == "proposal"}
    if fields.keys() != NLP_ALLOWED_FIELDS:
        raise NLPError("SCHEMA_MISMATCH")
    matcher = phrase_matcher(vocab)
    owners = {}
    for key, item in fields.items():
        if key == "edad":
            continue
        patterns = [tokenize(alias)[1] for alias in item["nlp_aliases"] + config["aliases"].get(key, [])]
        for pattern in patterns:
            signature = tuple(token.text for token in pattern)
            if not signature or owners.setdefault(signature, key) != key:
                raise NLPError("PATTERNS_INVALID")
        matcher.add(key, patterns)
    return matcher


def _clauses(text, boundary):
    # Los índices base siempre proceden del texto original.
    start = 0
    for match in boundary.finditer(text):
        punctuation = match.group() in ("?", "¿")
        if match.start() > start:
            yield start, match.start(), punctuation
        start = match.end()
    if start < len(text):
        yield start, len(text), False


def _last(pattern, text):
    return next(reversed(list(pattern.finditer(text))), None)


def _context(before, clause, question, rules, previous="patient", prior_negative=False):
    patient = _last(rules["patient"], before)
    other = _last(rules["other"], before)
    if patient and (not other or patient.start() >= other.end()):
        experiencer = "patient"
    elif other:
        experiencer = "other"
    else:
        experiencer = previous
    scope = before[max(patient.end() if patient else 0, other.end() if other else 0):]
    negative = _last(rules["negative"], scope)
    positive = _last(rules["positive"], scope)
    historical = bool(rules["historical"].search(clause))
    hypothetical = question or rules["hypothetical"].search(scope)
    doubtful = bool(rules["uncertain"].search(clause))
    negated = (not positive and prior_negative) if not negative else (
        not positive or positive.start() <= negative.end() + 1
        or bool(re.search(r"\bni\b", scope[negative.end():positive.start()]))
    )
    if negative and len(list(rules["negative"].finditer(scope))) > 1 and not positive:
        doubtful = True
    if hypothetical or doubtful:
        return "uncertain", "unknown" if hypothetical else ("historical" if historical else "current"), experiencer
    return ("negated" if negated else "affirmed"), ("historical" if historical else "current"), experiencer


_AGE_UNIT = r"a(?:ñ|n\u0303?)os?|mes(?:es)?|d(?:í|i\u0301?)as?"
_AGE = re.compile(r"(?<![\w.,/−–-])(?P<value>[0-9]{1,3}(?:[.,][0-9]{1,3})?)\s+"
                  rf"(?P<unit>{_AGE_UNIT})(?P<explicit>\s+de\s+edad)?\b", re.I)
_AGE_TAIL = re.compile(rf"^\s*(?:aprox|casi|y medio|(?:a|o|y|[-–/])\s*\d+\s+(?:{_AGE_UNIT})\b)", re.I)
_BEFORE_AGE = re.compile(r"\bpaciente\s+(?:var[oó]n\s+|mujer\s+)?de\s*$", re.I)
_UNITS = {"ano": "años", "anos": "años", "mes": "meses", "meses": "meses", "dia": "días", "dias": "días"}


def _age_candidate(text, match, start, end):
    before = text[start:match.start()]
    if not (match["explicit"] or _BEFORE_AGE.search(before)):
        return None
    if _AGE_TAIL.match(text[match.end():end]):
        return None
    if re.search(r"(?:\d(?:\s+(?:años?|mes(?:es)?|días?))?\s*(?:a|o|y|[-–/])\s*|entre\s+|unos\s+|aproximadamente\s+)$", before, re.I):
        return None
    token = match["value"].replace(",", ".")
    amount = float(token) if "." in token else int(token)
    unit = _UNITS[_fold(match["unit"])]
    return amount, unit


def _proposal(field, value, text, start, end, context, source, version, rule_id, representation=None):
    assertion, temporality, experiencer = context
    reason = ("other_experiencer" if experiencer != "patient" else
              "noncurrent" if temporality != "current" else
              "uncertain" if assertion == "uncertain" else
              "age_unit_requires_review" if representation and representation["original_unit"] != "años" else
              "explicit_mention")
    return {
        "proposal_id": str(uuid5(NAMESPACE_OID, f"{source}:{version}:{field}:{start}:{end}")), "field_id": field,
        "proposed_value": value if reason == "explicit_mention" else None,
        "evidence": text[start:end], "span_start": start, "span_end": end,
        "assertion": assertion, "temporality": temporality, "experiencer": experiencer,
        "source": source, "review_status": "pending", "reason_code": reason,
        "rule_id": rule_id, "rules_version": version,
        **({"representation": representation} if representation else {}),
    }


def _distinct(proposals):
    seen = {}
    for item in proposals:
        key = item["field_id"], item["assertion"], item["temporality"], item["experiencer"], item["proposed_value"]
        if "representation" in item:
            rep = item["representation"]
            key += rep["original_value"], rep["original_unit"]
        if key in seen:
            seen[key].setdefault("additional_evidence", []).append({
                name: item[name] for name in ("evidence", "span_start", "span_end")
            })
        else:
            seen[key] = item

    counts = Counter(item["field_id"] for item in seen.values()
                     if item["reason_code"] in {"explicit_mention", "age_unit_requires_review"})
    for item in seen.values():
        if counts[item["field_id"]] > 1 and item["reason_code"] in {"explicit_mention", "age_unit_requires_review"}:
            item.update(assertion="conflict", proposed_value=None, reason_code="contradictory_mentions")
        yield item


def extract_entities(text: str, schema: dict, source: str) -> list[dict]:
    if not isinstance(text, str) or not text.strip():
        raise NLPError("EMPTY_TEXT")
    if len(text) > 4000:
        raise NLPError("INPUT_TOO_LONG")
    if source not in ("nlp_text", "nlp_voice"):
        raise NLPError("INVALID_SOURCE")
    try:
        config, rules = _configuration()
        tokenize, phrase_matcher = _patterns()
        original, folded = tokenize(text)
        matcher = _matcher(schema, config, tokenize, phrase_matcher, folded.vocab)
    except NLPError:
        raise
    except Exception:
        # Las excepciones de dependencias pueden contener argumentos internos.
        raise NLPError("MODEL_MISSING") from None
    candidates = []
    occupied = set()
    matches = sorted(matcher(folded), key=lambda item: (item[1] - item[2], item[1], item[0]))
    for match_id, left, right in matches:
        span = range(left, right)
        if not occupied.intersection(span):
            candidates.append((original[left].idx, original[right - 1].idx + len(original[right - 1]),
                               folded.vocab.strings[match_id], None))
            occupied.update(span)
    candidates.extend((match.start(), match.end(), "edad", match) for match in _AGE.finditer(text))
    proposals = []
    previous = "patient"
    prior_negative = prior_hypothetical = False
    ordered = sorted(candidates, key=lambda item: item[0])
    for start, end, question in _clauses(text, rules["boundary"]):
        clause = _fold(re.sub(r"\bsí\b", "afirma", text[start:end], flags=re.I))
        conditional = prior_hypothetical or question or bool(rules["hypothetical"].match(clause.lstrip()))

        for left, right, field, age in ordered:
            if not start <= left < right <= end:
                continue
            before = _fold(re.sub(r"\bsí\b", "afirma", text[start:left], flags=re.I))
            context = _context(before, clause, conditional, rules, previous, prior_negative)
            assertion = context[0]
            value = int(assertion == "affirmed")
            rep = None
            rule = "clinical_alias"
            if age:
                candidate = _age_candidate(text, age, start, end)
                if candidate is None:
                    continue
                amount, unit = candidate
                original_age = OriginalRepresentation(amount, unit, source)
                rep = canonical_representation("edad", original_age)
                if validate_capture({"edad": amount}, {"edad": "observed"},
                                    representations={"edad": original_age})["backend_errors"]:
                    continue
                if assertion == "negated":
                    context = ("uncertain", *context[1:])
                value, rule = amount, "explicit_age"
            elif field == "consumo_pescado_rio":
                if not rules["fish"].search(before):
                    continue
                rule = "river_fish_consumption"
            elif field == "lactancia_actual":
                if not rules["lactation"].search(clause):
                    context = ("uncertain", *context[1:])
                rule = "lactation"
            elif field == "embarazo_actual":
                if _fold(text[left:right]) == "embarazo" and not rules["pregnancy"].search(clause):
                    context = ("uncertain", *context[1:])
                rule = "pregnancy"
            item = _proposal(field, value, text, left, right, context, source, config["version"], rule, rep)
            item["clause"] = text[start:end].strip()
            proposals.append(item)
        scope = _context(clause, clause, conditional, rules, previous, prior_negative)
        previous = scope[2]
        delimiter = text[end:end + 1]
        prior_negative = delimiter == "," and scope[0] == "negated"
        prior_hypothetical = conditional and delimiter not in {".", "!", "?", ";", "\n"}
        if delimiter and delimiter in ".!?;\n":
            previous = "unknown" if previous == "other" else previous
    return list(_distinct(proposals))


def review_proposals(proposals, decisions, current_record, expected_version) -> dict:
    """Construye un parche atómico y estructurado. Los conflictos anulan el lote."""
    patch = {
        "expected_version": expected_version, "values": {}, "field_status": {},
        "field_provenance": {}, "representations": {}, "conflicts": {}, "review_status": {},
    }
    conflicts = patch["conflicts"]
    if current_record["version"] != expected_version:
        conflicts["batch"] = "version_conflict"
        return patch
    ids = {item["proposal_id"] for item in proposals}
    if len(ids) != len(proposals) or decisions.keys() - ids:
        conflicts["batch"] = "invalid_decisions"
        return patch
    for item in proposals:
        proposal_id = item["proposal_id"]
        field = item["field_id"]
        decision = decisions.get(proposal_id, {})
        action = decision.get("action", "pending")
        patch["review_status"][proposal_id] = "rejected" if action == "reject" else "pending"
        if item.get("case_id", current_record.get("case_id")) != current_record.get("case_id") or (
                item.get("case_version", expected_version) != expected_version):
            conflicts[proposal_id] = "different_case_or_version"
            continue
        if action in {"pending", "reject"}:
            continue
        if field not in NLP_ALLOWED_FIELDS or item["source"] not in {"nlp_text", "nlp_voice"}:
            conflicts[proposal_id] = "invalid_proposal"
            continue
        reason = item["reason_code"]
        if action not in {"accept", "correct"} or (reason != "explicit_mention" and not (
                action == "correct" and field == "edad" and reason == "age_unit_requires_review")):
            conflicts[proposal_id] = "requires_independent_manual_entry"
            continue
        if (item["experiencer"], item["temporality"]) != ("patient", "current") or (
                item["assertion"] not in {"affirmed", "negated"}):
            conflicts[proposal_id] = "requires_independent_manual_entry"
            continue
        value = decision.get("value") if action == "correct" else item["proposed_value"]
        reps = {}
        old_rep = current_record.get("representations", {}).get(field)
        if field == "edad":
            unit = decision.get("unit") if action == "correct" else "años"
            if unit not in _UNITS.values():
                conflicts[proposal_id] = "invalid_capture_value"
                continue
            reps[field] = OriginalRepresentation(value, unit, item["source"])
        validation = validate_capture({field: value}, {field: "observed"}, representations=reps)
        if any(validation.values()):
            conflicts[proposal_id] = "invalid_capture_value"
            continue
        unit_changed = field == "edad" and old_rep is not None and old_rep.original_unit != unit
        observed_changed = current_record["field_status"].get(field) == "observed" and (
            current_record["values"].get(field) != value or unit_changed
        )
        if observed_changed and decision.get("replace") is not True:
            conflicts[proposal_id] = "replace_confirmation_required"
            continue
        if field in patch["values"]:
            conflicts[proposal_id] = "duplicate_field_decision"
            continue
        patch["values"][field] = value
        patch["field_status"][field] = "observed"
        patch["field_provenance"][field] = {
            "source": item["source"], "recorded_at": datetime.now(UTC).isoformat(), "review_status": "accepted",
        }
        patch["representations"].update(reps)
        patch["review_status"][proposal_id] = "accepted"
    if conflicts:
        for key in ("values", "field_status", "field_provenance", "representations"):
            patch[key].clear()
        for key, status in patch["review_status"].items():
            if status == "accepted":
                patch["review_status"][key] = "pending"
    return patch
