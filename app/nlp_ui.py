"""Asistente de sesión. Aplica únicamente al editor; Storage verifica la versión."""

from uuid import uuid4

import streamlit as st

from app.capture_contract import CAPTURE_SCHEMA
from app.nlp_engine import NLPError, extract_entities, review_proposals
from app.voice_ui import render_voice
from app.storage import ReferenceError, StorageError

_ERRORS = {
    "EMPTY_TEXT": "Escriba un texto para extraer propuestas.",
    "INPUT_TOO_LONG": "El texto supera el límite de 4000 caracteres.",
    "version_conflict": "Conflicto de versión. Abra la versión vigente para volver a revisar.",
    "replace_confirmation_required": "Confirme expresamente el reemplazo del valor observado.",
    "invalid_capture_value": "Revise el valor o la unidad según el contrato de captura.",
    "duplicate_field_decision": "Seleccione una sola propuesta para este campo.",
    "requires_independent_manual_entry": "Esta mención requiere captura manual independiente.",
}

_ACTIONS = {"pending": "Pendiente", "accept": "Aceptar", "correct": "Corregir", "reject": "Rechazar"}
_CONTEXT = {
    "affirmed": "Afirmada", "negated": "Negada", "uncertain": "Incierta", "conflict": "Contradictoria",
    "current": "Actual", "historical": "Histórica", "unknown": "Sin determinar",
    "patient": "Paciente", "other": "Tercero",
}


def prepare_controls(editor):
    """Se ejecuta al comenzar el rerun, antes de instanciar controles de captura."""
    patch = editor.nlp_pending
    if patch is None:
        return
    editor.nlp_pending = None
    for key, value in patch["values"].items():
        rep = patch["representations"].get(key)
        controls = {f"value:{key}": "yes" if value == 1 else "no"}
        if rep:
            controls = {f"value:{key}": float(value), f"unit:{key}": rep.original_unit, f"status:{key}": "auto"}
        for control, selected in controls.items():
            st.session_state[f"capture:{editor.case_id}:{editor.context}:{control}"] = selected
        editor.nlp_applied[key] = (value, rep, patch["field_provenance"][key])


def _decision(item, prefix, label, current, current_rep, confirmed):
    key = f'{prefix}:{item["proposal_id"]}'
    reason = item["reason_code"]
    options = ["pending", "reject"]
    if reason == "explicit_mention":
        options = ["pending", "accept", "reject", "correct"]
    elif reason == "age_unit_requires_review":
        options.append("correct")
    st.write(label)
    for evidence in [item, *item.get("additional_evidence", [])]:
        st.text(evidence["evidence"])
    if item["clause"] != item["evidence"]:
        st.text(item["clause"])
    st.caption(" · ".join(_CONTEXT[item[name]] for name in ("assertion", "temporality", "experiencer")))
    if item["field_id"] == "edad":
        rep = item["representation"]
        st.caption(f'{rep["original_value"]} {rep["original_unit"]}')
    elif item["proposed_value"] is not None:
        st.caption("Propuesta: Sí" if item["proposed_value"] == 1 else "Propuesta: No")
    if current_rep:
        st.caption(f"En la ficha: {current_rep.original_value} {current_rep.original_unit}")
    elif current is not None:
        st.caption("En la ficha: Sí" if current == 1 else "En la ficha: No")
    action = st.selectbox(f"Decisión · {label}", options, format_func=_ACTIONS.__getitem__, key=f"{key}:action")
    result = {"action": action}
    if action == "correct":
        if item["field_id"] == "edad":
            units = ("años", "meses", "días")
            result["value"] = st.number_input(f"Valor corregido · {label}", value=float(rep["original_value"]),
                                              step=0.1, key=f"{key}:amount")
            result["unit"] = st.selectbox("Unidad revisada", units, index=units.index(rep["original_unit"]),
                                          key=f"{key}:unit")
        else:
            result["value"] = st.selectbox(f"Valor corregido · {label}", (0, 1), index=None,
                                           format_func=lambda v: "Sí" if v else "No", key=f"{key}:value")
    if action in {"accept", "correct"} and (current is not None or confirmed is not None):
        result["replace"] = st.checkbox(f"Confirmar reemplazo · {label}", key=f"{key}:replace")
    return result


def _stage(editor, storage, proposals, decisions, values, statuses, representations):
    try:
        row = storage.get_case(editor.case_id)
    except ReferenceError as error:
        if error.code != "case_not_found" or editor.version is not None:
            st.error("No se pudo verificar la ficha en SQLite. Se conserva la edición.")
            return
        row = None
    except StorageError:
        st.error("No se pudo comprobar la versión en SQLite. Se conserva la edición.")
        return
    current = {"case_id": editor.case_id, "version": row["version"] if row else None}
    confirmed = current | {"values": editor.values, "field_status": editor.statuses,
                           "representations": editor.representations}
    patch = review_proposals(proposals, decisions, confirmed, editor.version)
    if not patch["conflicts"]:
        temporary = current | {"values": values, "field_status": statuses, "representations": representations}
        patch = review_proposals(proposals, decisions, temporary, editor.version)
    if patch["conflicts"]:
        for message in dict.fromkeys(patch["conflicts"].values()):
            st.error(_ERRORS.get(message, "No se pudo aplicar la revisión. Se conserva la edición."))
        return
    pending = [item for item in proposals if patch["review_status"][item["proposal_id"]] == "pending"]
    rejected = sum(status == "rejected" for status in patch["review_status"].values())
    if len(pending) == len(proposals):
        st.info("Seleccione una decisión para al menos una propuesta.")
        return
    editor.nlp_pending = patch if patch["values"] else None
    editor.nlp_batch = (*editor.nlp_batch[:3], pending) if pending else None
    message = (
        f"Cambios aplicados al formulario ({len(patch['values'])}). Revise la ficha y guarde para crear una versión."
        if patch["values"] else "Revisión procesada sin cambios en la ficha."
    )
    st.session_state["nlp_notice"] = f"{message} Rechazadas {rejected}. Pendientes {len(pending)}."
    st.rerun()


def render_assistant(editor, storage, values, statuses, representations, field_label):
    prefix = f"nlp:{editor.case_id}:{editor.version}:{editor.context}"
    with st.container(border=True):
        st.subheader("Asistente de texto")
        if notice := st.session_state.pop("nlp_notice", None):
            st.info(notice)
        mode = st.radio("Origen del texto", ("Texto", "Voz"), horizontal=True, key=f"{prefix}:source")
        if mode == "Voz":
            source = "nlp_voice"
            text = render_voice(editor, prefix)
        else:
            source = "nlp_text"
            editor.speech_session.clear()
            text = st.text_area("Texto para revisar", key=f"{prefix}:text",
                                help="Use datos ficticios. El texto y la evidencia permanecen en la sesión.")
        if st.button("Extraer propuestas", key=f"{prefix}:extract", disabled=text is None):
            editor.nlp_batch = None
            try:
                proposals = extract_entities(text, CAPTURE_SCHEMA, source)
            except NLPError as error:
                st.warning(_ERRORS.get(str(error), "Asistente indisponible. Puede continuar con la captura manual."))
            else:
                editor.nlp_batch = (prefix, uuid4().hex, (source, text), [
                    item | {"case_id": editor.case_id, "case_version": editor.version} for item in proposals
                ])
        if editor.nlp_batch is None:
            return
        context, batch, original, proposals = editor.nlp_batch
        if context != prefix or original != (source, text):
            editor.nlp_batch = None
            st.info("Ejecute otra extracción para revisar el texto actual.")
            return
        if not proposals:
            st.info("No se encontraron menciones de los campos autorizados.")
            return
        decisions = {}
        for item in proposals:
            key = item["field_id"]
            decisions[item["proposal_id"]] = _decision(
                item, f"{prefix}:{batch}", field_label(key), values.get(key),
                representations.get(key), editor.values.get(key),
            )
        if st.button("Aplicar revisión al formulario", key=f"{prefix}:apply"):
            _stage(editor, storage, proposals, decisions, values, statuses, representations)
