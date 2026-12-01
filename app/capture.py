"""Editor local de fichas y laboratorio sobre el contrato de captura v0.2.0."""

from dataclasses import dataclass, field, replace
from datetime import date, datetime, UTC
from uuid import uuid4

import streamlit as st

from app.capture_contract import (
    GROUP_MEMBERS, MISSING_STATES, OPERATIONAL_FIELDS, RAW_FIELDS, ContractError,
    LabResult, LabSample, OriginalRepresentation, _LAB_MATRICES, _TIME_UNITS,
    _BURN_FREQUENCY, _DIET_FREQUENCIES, canonical_representation, project_prelab, validate_capture,
)
from app.nlp_ui import prepare_controls, render_assistant
from app.storage import EXTRA_PRIVATE_FIELDS, CaseDraft, StorageError, ValidationError, VersionConflict
from app.territorial_ui import render_geography

WARNING = (
    "Prototipo experimental. Utilizar exclusivamente datos ficticios. "
    "No sustituye la evaluación clínica ni constituye un sistema de diagnóstico validado."
)
SESSION = "capture_editor"
STATES = {
    "not_recorded": "Sin registrar", "unknown": "Desconocido", "not_evaluated": "No evaluado",
    "not_applicable": "No aplica", "pending": "Pendiente", "refused": "Rehusado", "observed": "Observado",
}
BINARY = {"yes": "Sí", "no": "No"} | {key: label for key, label in STATES.items() if key != "observed"}
STATUS = {"draft": "Borrador", "validated": "Finalizada", "archived": "Archivada"}
SECTIONS = {
    "notificacion": "Notificación", "paciente": "Paciente", "exposicion": "Exposición y dieta",
    "clinica": "Manifestaciones clínicas", "laboratorio": "Laboratorio · datos originales de ficha",
    "identificacion": "Identificación privada", "cierre": "Cierre y datos privados",
    "operativos": "Campos operativos",
}
LABELS = {item["field_id"]: item["label"] for item in RAW_FIELDS}
REASONS = {
    "required_to_finalize": "Campo obligatorio para finalizar.",
    "invalid_value": "Revisar el tipo o formato.",
    "backend_validation": "Revisar límites o coherencia de los datos.",
    "burn_period_unknown": "El periodo del simulador sigue sin determinar.",
    "duration_compatibility_unverified": "Falta una referencia de compatibilidad para la duración.",
    "frequency_period_incompatible": "El periodo registrado difiere del periodo del modelo.",
    "unsupported_age_unit": "Unidad de edad fuera de las opciones del contrato.",
    "unknown_category": "El texto original queda fuera del vocabulario verificado.",
    "vocabulary_unavailable": "El vocabulario verificado está indisponible.",
}
LAB_FIELDS = {f["field_id"]: f for f in OPERATIONAL_FIELDS if "unit_field" in f}
MATRICES = {"cabello": "Cabello", "orina": "Orina", "sangre": "Sangre", "cordon": "Cordón umbilical"}
UNITS = sorted({f["unit"] for f in LAB_FIELDS.values()})


def _original_text(value):
    return value if value and value.strip() else None


def field_label(key):
    return LABELS.get(key, key.replace("_", " ").capitalize())


@dataclass
class Editor:
    case_id: str = field(default_factory=lambda: str(uuid4()))
    context: str = field(default_factory=lambda: uuid4().hex)
    version: int | None = None
    patient_id: str | None = None
    record_status: str = "draft"
    values: dict = field(default_factory=dict)
    statuses: dict = field(default_factory=dict)
    provenance: dict = field(default_factory=dict)
    representations: dict = field(default_factory=dict)
    private: dict = field(default_factory=dict)
    controls: dict = field(default_factory=dict)
    defaults: dict = field(default_factory=dict)

    speech_session: dict = field(default_factory=dict)
    nlp_batch: tuple | None = None
    nlp_pending: dict | None = None
    nlp_applied: dict = field(default_factory=dict)

    @classmethod
    def from_record(cls, row):
        private = row.get("private", {})
        hidden_values = private.get("values", {})
        provenance = {key: dict(item) for key, item in row["field_provenance"].items()}
        for key, item in private.get("field_provenance", {}).items():
            provenance.setdefault(key, {}).update(item)
        sources = private.get("field_representations", {})
        return cls(
            case_id=row["case_id"], version=row["version"], patient_id=row.get("patient_id"),
            record_status=row["record_status"],
            values=row["values"] | row.get("identity", {}) | {
                key: value for key, value in hidden_values.items() if key not in EXTRA_PRIVATE_FIELDS
            },
            statuses=row["field_status"] | private.get("field_status", {}),
            provenance=provenance,
            private={key: value for key, value in hidden_values.items() if key in EXTRA_PRIVATE_FIELDS},
            representations={
                key: OriginalRepresentation(item["original_value"], item["original_unit"], **sources[key])
                for key, item in row["field_representations"].items()
            },
        )

    @property
    def dirty(self):
        return any(value != self.defaults[key] for key, value in self.controls.items())

    @property
    def case_dirty(self):
        return any(value != self.defaults[key] for key, value in self.controls.items() if not key.startswith("lab:"))

    def widget(self, widget, label, key, default=None, *, options=None, **kwargs):
        self.defaults.setdefault(key, default)
        saved = self.controls.get(key, default)
        widget_key = f"capture:{self.case_id}:{self.context}:{key}"
        if options is not None:
            options = tuple(options)
            if widget_key not in st.session_state:
                st.session_state[widget_key] = saved if saved in options else None
            elif st.session_state[widget_key] not in options and st.session_state[widget_key] is not None:
                st.session_state[widget_key] = None
            result = widget(label, options, index=None, key=widget_key, **kwargs)
        else:
            if widget_key not in st.session_state:
                st.session_state[widget_key] = saved
            result = widget(label, value=None, key=widget_key, **kwargs)
        self.controls[key] = result
        return result

    def draft(self, values, statuses, representations, private, finalizing):
        provenance = dict(self.provenance)
        for key in values.keys() | statuses.keys():
            if (self.values.get(key), self.statuses.get(key), self.representations.get(key)) != (
                values.get(key), statuses.get(key), representations.get(key)
            ):
                reviewed = self.nlp_applied.get(key)
                if reviewed:
                    provenance[key] = reviewed[2]
                else:
                    provenance[key] = {"source": "manual", "recorded_at": datetime.now(UTC).isoformat()}
        return CaseDraft(values, statuses, provenance, representations, private, self.case_id, self.patient_id,
                         "validated" if finalizing else "draft")


def _choice_field(editor, item, value, vocabularies):
    key = item["field_id"]
    verified = item.get("verified_cohort_display_values", {})
    options = vocabularies.get(key) or item.get("choices") or tuple(verified.values())
    labels = {code: display for display, code in verified.items()}
    labels.update({"Mineria": "Minería", "F": "F · Femenino", "M": "M · Masculino"})
    if options:
        mode = editor.widget(st.selectbox, f"{field_label(key)} · origen", f"mode:{key}",
                             "canónico" if value in options else "original", options=("original", "canónico"))
        if mode == "canónico":
            return editor.widget(st.selectbox, field_label(key), f"catalog:{key}", value, options=options,
                                 format_func=lambda item: labels.get(item, item))
    elif editor.controls.get(f"mode:{key}") == "canónico":
        # Si se retira el vocabulario, continuar editando el código ya elegido como texto.
        editor.controls[f"value:{key}"] = editor.controls.get(f"catalog:{key}") or ""
        editor.controls[f"mode:{key}"] = "original"
    return _original_text(editor.widget(st.text_input, field_label(key), f"value:{key}", value or ""))


def _input_field(editor, item, vocabularies):
    key, kind = item["field_id"], item["capture_type"]
    value = editor.values.get(key)
    status = editor.statuses.get(key, "observed" if value is not None else "not_recorded")
    label = field_label(key)
    if item.get("unit"):
        label = f"{label} ({item['unit']})"
    if item.get("professional_confirmation"):
        label = f"{label} · revisión profesional"
    if kind == "binary":
        default = ("yes" if value == 1 else "no") if value is not None else status
        answer = editor.widget(st.selectbox, label, f"value:{key}", default, options=BINARY,
                               format_func=BINARY.__getitem__)
        return (int(answer == "yes"), "observed") if answer in ("yes", "no") else (None, answer or "not_recorded")

    if kind in ("integer", "number"):
        initial = float(value) if value is not None and kind == "number" else value
        result = editor.widget(st.number_input, label, f"value:{key}", initial, step=1 if kind == "integer" else 0.1)
    elif kind == "date":
        selected = editor.widget(st.date_input, label, f"value:{key}", date.fromisoformat(value) if value else None,
                                 min_value=date.min, max_value=date.max, format="YYYY-MM-DD")
        result = selected.isoformat() if selected else None
    elif kind in ("select", "category"):
        result = _choice_field(editor, item, value, vocabularies)
    else:
        widget = st.text_area if kind == "textarea" else st.text_input
        hint = {"partial_date": "AAAA-MM o AAAA-MM-DD", "grouped": "Selección original consignada"}
        result = _original_text(editor.widget(widget, label, f"value:{key}", value or "", help=hint.get(kind)))

    states = {"auto": "Según el valor"} | {k: v for k, v in STATES.items() if k != "observed"}
    explicit = editor.widget(st.selectbox, f"{label} · estado", f"status:{key}",
                             "auto" if status in ("observed", "not_recorded") else status,
                             options=states, format_func=states.__getitem__)
    if explicit not in (None, "auto"):
        return None, explicit
    return result, "observed" if result is not None else "not_recorded"


def _representation(editor, key, value):
    original = editor.representations.get(key)
    if key == "edad":
        unit = editor.widget(st.selectbox, "Unidad de edad", f"unit:{key}",
                             original.original_unit if original else "años", options=("años", "meses", "días"))
    else:
        unit = editor.widget(st.text_input, f"{field_label(key)} · unidad y periodo originales",
                             f"unit:{key}", original.original_unit if original else "",
                             help="Para frecuencias dietéticas comparables use días/30.").strip()
    basis = original.compatibility_basis if original else None
    if key in _TIME_UNITS:
        basis = editor.widget(st.text_input, f"{field_label(key)} · referencia técnica de equivalencia",
                              f"basis:{key}", basis or "", help=f"Unidad comparable: {_TIME_UNITS[key]}.").strip() or None
    if value is None or (not unit and key != "edad"):
        return None
    reviewed = editor.nlp_applied.get(key)
    reviewed_rep = reviewed[1] if reviewed else None
    if reviewed_rep and (value, unit) == (reviewed_rep.original_value, reviewed_rep.original_unit):
        rep = reviewed_rep
    else:
        provenance = original.provenance if original else "captura_manual"
        if original and provenance in {"nlp_text", "nlp_voice"} and (value, unit) != (
                original.original_value, original.original_unit):
            provenance = "captura_manual"
        rep = OriginalRepresentation(value, unit or "", provenance, basis)
    try:
        canonical = canonical_representation(key, rep)
    except ContractError:
        return rep
    if canonical["exclusion_reason"]:
        st.caption(REASONS.get(canonical["exclusion_reason"], canonical["exclusion_reason"]))
    elif key == "edad":
        approximation = " (aproximación técnica)" if unit == "días" else ""
        st.caption(f"Equivalente en años: {canonical['canonical_value']:.6g}{approximation}")
    return rep


def _registry():
    for item in RAW_FIELDS:
        yield item
        for key in GROUP_MEMBERS.get(item["field_id"], ()):
            yield {"field_id": key, "capture_type": "binary", "section": item["section"]}
    for item in OPERATIONAL_FIELDS:
        section = "laboratorio" if item["storage"] == "lab" else "operativos"
        yield item | {"section": section}
        if "unit_field" in item:
            yield {"field_id": item["unit_field"], "capture_type": "select", "section": section, "choices": UNITS}


def render_fields(editor, vocabularies):
    values, statuses, representations = {}, {}, {}
    private = dict(editor.private)
    registry = tuple(_registry())
    for section, title in SECTIONS.items():
        with st.expander(title, expanded=section == "notificacion"):
            for item in (entry for entry in registry if entry["section"] == section):
                key = item["field_id"]
                value, status = _input_field(editor, item, vocabularies)
                if value is not None or key in editor.values or status != "not_recorded":
                    values[key] = value
                if key in values or key in editor.statuses:
                    statuses[key] = status
                if key in {"edad", _BURN_FREQUENCY, *_DIET_FREQUENCIES, *_TIME_UNITS}:
                    rep = _representation(editor, key, value)
                    if rep is not None:
                        representations[key] = rep
            if section == "cierre":
                other = editor.widget(st.text_area, "Otra exposición · texto privado", "other_exposure_text",
                                      private.get("other_exposure_text") or "")
                if other or "other_exposure_text" in private:
                    private["other_exposure_text"] = other or None
    return values, statuses, representations, private


def _table(rows, fields):
    st.dataframe([{label: row.get(key) for key, label in fields.items()} for row in rows],
                 hide_index=True, width="stretch")


def _laboratory(storage, editor):
    if editor.version is None:
        st.caption("Guarde la ficha para registrar muestras y resultados en una versión.")
        return
    cid, version = editor.case_id, editor.version
    history = storage.get_lab_history(cid, version)
    samples = {row["sample_id"]: row for row in history["lab_samples"]}
    results = {row["result_id"]: row for row in history["lab_results"]}
    use = editor.widget
    metadata = {"source": "captura_manual"}
    with st.expander("Muestras"):
        _table(samples.values(), {"sample_id": "ID", "matrix": "Matriz", "sample_date": "Toma",
                                  "sent_date": "Envío", "hair_segment_cm": "Segmento (cm)",
                                  "supersedes_sample_id": "Corrige a"})
        matrix = use(st.selectbox, "Matriz biológica", "lab:matrix", options=MATRICES, format_func=MATRICES.__getitem__)
        taken = use(st.date_input, "Fecha de toma de la muestra", "lab:taken")
        sent = use(st.date_input, "Fecha de envío de la muestra", "lab:sent")
        segment = use(st.number_input, "Segmento capilar (cm)", "lab:segment", step=0.1) if matrix == "cabello" else None
        supersedes = use(st.selectbox, "Muestra anterior que corrige", "lab:sample_correction", options=samples)
        if st.button("Guardar muestra", disabled=matrix is None):
            storage.save_lab_sample(cid, version, LabSample(matrix, taken.isoformat() if taken else None,
                                                           sent.isoformat() if sent else None, segment),
                                    provenance=metadata, supersedes_sample_id=supersedes)
            _lab_saved(editor, "Muestra guardada.", {"matrix", "taken", "sent", "segment", "sample_correction"})
    with st.expander("Resultados"):
        _table(results.values(), {"result_id": "ID", "sample_id": "Muestra", "analyte": "Analito",
                                  "original_value": "Valor original", "original_unit": "Unidad original",
                                  "validated": "Validación", "supersedes_result_id": "Corrige a"})
        sample = use(st.selectbox, "Muestra del resultado", "lab:result_sample", options=samples)
        analyte = use(st.text_input, "Analito (Hg cuando corresponda)", "lab:analyte", "")
        value = use(st.number_input, "Valor medido", "lab:result_value", step=0.1)
        unit = use(st.text_input, "Unidad original", "lab:result_unit", "", help="ug/g, ug/g Cr o ug/L según la muestra.")
        validated = use(st.selectbox, "Validación profesional", "lab:validated", options=(0, 1),
                        format_func=lambda item: "Validado" if item else "No validado")
        supersedes = use(st.selectbox, "Resultado anterior que corrige", "lab:result_correction",
                         options=[key for key, answer in results.items() if answer["sample_id"] == sample])
        if st.button("Guardar resultado", disabled=sample is None):
            storage.save_lab_result(cid, version, LabResult(sample, analyte.strip(), value, _original_text(unit),
                                                             validated, "captura_manual"),
                                    supersedes_result_id=supersedes)
            _lab_saved(editor, "Resultado guardado.", {"result_sample", "analyte", "result_value",
                                                       "result_unit", "validated", "result_correction"})
    with st.expander("Panel de resultados"):
        chosen = []
        for key, item in LAB_FIELDS.items():
            matching = [rid for rid, answer in results.items() if samples[answer["sample_id"]]["matrix"] == _LAB_MATRICES[key]]
            result_id = use(st.selectbox, f"{field_label(key)} · {item['unit']}", f"lab:panel:{key}", options=matching)
            if result_id is not None:
                chosen.append((key, result_id))
        reference = use(st.selectbox, "Muestra preanalítica de referencia", "lab:reference",
                        options=tuple(dict.fromkeys(results[rid]["sample_id"] for _, rid in chosen)))
        if st.button("Guardar panel", disabled=not chosen):
            storage.save_lab_panel(cid, version, chosen, preanalytic_sample_id=reference, provenance=metadata)
            _lab_saved(editor, "Panel guardado.", {"reference", *(f"panel:{key}" for key in LAB_FIELDS)})
        _table(history["lab_panels"], {"panel_id": "Panel", "case_version": "Versión", "created_at": "Registro"})
        panel_id = st.selectbox("Consultar panel", [row["panel_id"] for row in history["lab_panels"]],
                               index=None, key=f"panel-view:{editor.context}")
        if panel_id:
            panel = storage.get_lab_panel(panel_id)
            _table(({"field": field_label(key), "value": None if value is None else str(value)}
                    for key, value in panel["projection"].items()),
                   {"field": "Campo proyectado", "value": "Valor"})


def _lab_saved(editor, message, fields):
    # Cambia el contexto para rehidratar controles sin escribir en widgets ya creados.
    for field_id in fields:
        editor.controls.pop(f"lab:{field_id}", None)
        editor.defaults.pop(f"lab:{field_id}", None)
    editor.context = uuid4().hex
    st.session_state["capture_notice"] = message
    st.rerun()


def _show_validation(validation):
    for key, code in validation["errors"].items():
        st.error(f"{field_label(key)} · {REASONS.get(code, code)}")
    for key, reason in validation["backend_errors"].items():
        st.warning(f"{field_label(key)} · {reason}")


def _show_projection(draft, vocabularies):
    try:
        projected = project_prelab(draft.values, draft.field_status, vocabularies=vocabularies,
                                   representations=draft.field_representations)
    except ContractError:
        return
    if projected["exclusions"]:
        with st.expander("Campos excluidos de la proyección"):
            for key, reason in projected["exclusions"].items():
                st.write(f"{field_label(key)} · {REASONS.get(reason, reason)}")


def _navigate(storage, editor):
    rows = storage.list_cases()
    public = []
    for row in rows:
        values = storage.get_case(row["case_id"], row["version"])["values"]
        public.append(row | {"notified": values.get("fecha_notificacion"), "status": STATUS[row["record_status"]]})
    with st.expander("Registros e historial", expanded=editor.version is None):
        search = st.text_input("Buscar por ID de caso", key="capture-search").strip()
        shown = [row for row in public if search.lower() in row["case_id"].lower()]
        _table(shown, {"case_id": "Caso", "notified": "Notificación", "status": "Estado",
                       "version": "Versión vigente", "updated_at": "Última modificación"})
        target = st.selectbox("Caso local", [row["case_id"] for row in shown], index=None, key="capture-target")
        discard = st.checkbox("Descartar edición pendiente al cambiar de ficha", key=f"discard:{editor.context}") if editor.dirty else False
        if editor.dirty:
            st.warning("Hay cambios pendientes en esta ficha.")
        new = st.button("Nueva ficha")
        open_case = st.button("Abrir edición", disabled=target is None)
        if target:
            history = storage.get_case_history(target)
            _table((row | {"status": STATUS[row["record_status"]]} for row in history),
                   {"version": "Versión", "status": "Estado", "updated_at": "Modificación"})
            selected = st.selectbox("Consultar versión sin datos privados", [row["version"] for row in history],
                                    index=None, key=f"history:{target}")
            if selected:
                snapshot = storage.get_case(target, selected)
                _table(({"field": field_label(key), "value": None if value is None else str(value),
                         "status": snapshot["field_status"].get(key)}
                        for key, value in snapshot["values"].items()),
                       {"field": "Campo", "value": "Valor", "status": "Estado"})
        if new or open_case:
            if editor.dirty and not discard:
                st.warning("Guarde los cambios o confirme el descarte para cambiar de ficha.")
            else:
                st.session_state[SESSION] = Editor() if new else Editor.from_record(
                    storage.get_case(target, include_private=True))
                st.rerun()


def render_capture(storage, vocabularies):
    st.subheader("Captura y registros")
    st.caption("Ejecución local · Ficha epidemiológica v0.2.0")
    st.warning(WARNING)
    if SESSION not in st.session_state:
        st.session_state[SESSION] = Editor()
    editor = st.session_state[SESSION]
    notice = st.session_state.pop("capture_notice", None)
    if notice:
        st.success(notice)
    if editor.version:
        st.caption(f"Caso {editor.case_id} · Versión {editor.version} · {STATUS[editor.record_status]}")
    else:
        st.caption("Ficha nueva · pendiente de guardar")

    prepare_controls(editor)
    values, statuses, representations, private = render_fields(editor, vocabularies)
    for key, (value, rep, _) in list(editor.nlp_applied.items()):
        if (values.get(key), representations.get(key), statuses.get(key)) != (value, rep, "observed"):
            del editor.nlp_applied[key]
    render_assistant(editor, storage, values, statuses, representations, field_label)
    total = len(RAW_FIELDS)
    observed = sum(statuses.get(item["field_id"]) == "observed" for item in RAW_FIELDS)
    counts = [f"{label}: {sum(statuses.get(item['field_id'], 'not_recorded') == key for item in RAW_FIELDS)}"
              for key, label in STATES.items() if key in MISSING_STATES and key != "observed"]
    st.caption(f"{observed}/{total} campos originales observados · " + " · ".join(counts))
    st.caption("Para finalizar, registre la fecha de notificación.")
    validate, save, finalize = st.columns(3)
    reviewing = validate.button("Validar ficha")
    saving = save.button("Guardar borrador", disabled=editor.version is not None and not editor.case_dirty)
    finalizing = finalize.button("Finalizar ficha", disabled=editor.record_status == "validated" and not editor.case_dirty)
    draft = editor.draft(values, statuses, representations, private, finalizing)
    _show_projection(draft, vocabularies)

    try:
        if not st.session_state.get(f"capture-db-ready:{storage.path}"):
            storage.initialize_database()
            st.session_state[f"capture-db-ready:{storage.path}"] = True
        copying = editor.version is not None and render_geography(
            storage, editor.case_id, editor.version,
            allow_copy=not editor.dirty and editor.record_status in {"draft", "validated"},
        )
        if copying:
            draft = replace(draft, record_status=editor.record_status)
        needs_complete_record = finalizing or (copying and editor.record_status == "validated")
        if reviewing or saving or finalizing or copying:
            validation = validate_capture(values, statuses, finalizing=reviewing or needs_complete_record,
                                          representations=representations)
            _show_validation(validation)
            if reviewing and not any(validation.values()):
                st.success("Ficha apta para finalizar.")
            if (saving or finalizing or copying) and not validation["errors"] and (
                    not needs_complete_record or not validation["backend_errors"]):
                result = storage.save_case(draft, editor.version)
                st.session_state[SESSION] = Editor(
                    case_id=result["case_id"], version=result["version"], patient_id=editor.patient_id,
                    record_status=result["record_status"], values=values, statuses=statuses,
                    provenance=dict(draft.field_provenance), representations=representations, private=private,
                    controls={key: value for key, value in editor.controls.items() if key.startswith("lab:")},
                    defaults={key: value for key, value in editor.defaults.items() if key.startswith("lab:")},
                )
                message = f"Versión {result['version']} guardada."
                if result.get("warnings"):
                    message += " Revise un posible duplicado de paciente."
                st.session_state["capture_notice"] = message
                st.rerun()
        _navigate(storage, editor)
    except VersionConflict as error:
        st.error(f"Conflicto de versión: la versión vigente es {error.current_version}. Se conserva la edición.")
        _navigate(storage, editor)
    except StorageError as error:
        st.error(f"Operación SQLite sin confirmar ({error.code}). Se conserva la edición.")
    try:
        if editor.version is not None:
            _laboratory(storage, editor)
        else:
            st.caption("Guarde la ficha para registrar muestras y resultados.")
    except ValidationError as error:
        st.error(f"Revise los datos de laboratorio ({error.code}). Se conservan los valores introducidos.")
    except StorageError as error:
        st.error(f"Operación de laboratorio sin confirmar ({error.code}).")
    return editor
