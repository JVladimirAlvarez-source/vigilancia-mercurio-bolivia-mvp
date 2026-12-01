"""Audio efímero en Streamlit y entrega de texto editable al asistente existente."""

import os

import streamlit as st

from app.voice_engine import DEFAULT_MODEL_DIR, MAX_BYTES, SAMPLE_RATE, transcribe_audio

_MESSAGES = {
    "INVALID_AUDIO": "Use un WAV PCM de 16 bits, de uno o dos canales y entre 8 y 48 kHz.",
    "AUDIO_TOO_LARGE": "El audio supera el límite de 5 MiB.",
    "AUDIO_TOO_LONG": "El audio supera el límite de 60 segundos.",
    "EMPTY_AUDIO": "El audio está vacío.",
    "SILENT_AUDIO": "El audio es silencioso o el nivel es demasiado bajo.",
    "DEPENDENCY_MISSING": "Vosk no está disponible en este entorno. Puede continuar con Texto.",
    "MODEL_MISSING": "Falta el modelo local de voz. Puede continuar con Texto.",
    "MODEL_INVALID": "El modelo local de voz no pudo cargarse. Puede continuar con Texto.",
    "NO_SPEECH": "No se reconoció voz. Revise el audio o continúe con Texto.",
    "TRANSCRIPTION_FAILED": "No se pudo transcribir. Puede continuar con Texto.",
}


def render_voice(editor, prefix):
    state = editor.speech_session
    if state.get("prefix") != prefix:
        state.clear()
        state.update(prefix=prefix, epoch=0)
    epoch = state["epoch"]
    key = f"{prefix}:voice:{epoch}"

    mode = st.radio("Entrada de audio", ("Micrófono", "Archivo WAV"), horizontal=True, key=f"{prefix}:voice-mode")
    st.caption("Solo audio ficticio. Hasta 60 segundos y 5 MiB. Si el micrófono no está disponible, seleccione Archivo WAV.")
    if mode == "Micrófono":
        audio = st.audio_input("Grabar audio ficticio", sample_rate=SAMPLE_RATE, key=f"{key}:mic")
    else:
        audio = st.file_uploader("Cargar audio WAV", type=["wav"], max_upload_size=5, key=f"{key}:wav")

    if audio is not None:
        state.pop("ready", None)
        state.pop("confirmed_text", None)
        editor.nlp_batch = None

    if error := state.get("error"):
        st.warning(_MESSAGES[error])
    if state.get("ready"):
        st.warning("La voz puede omitir negaciones, alterar cantidades y confundir términos clínicos. "
                   "Corrija la transcripción antes de confirmarla.")
        message = "Revise la transcripción antes de extraer propuestas."
        if state["warnings"]:
            message += " El audio se convirtió localmente a PCM mono de 16 kHz."
        st.caption(message)

    transcribe, discard = st.columns(2)
    start = transcribe.button("Transcribir audio", disabled=audio is None, key=f"{key}:transcribe")
    clear = discard.button("Descartar audio y transcripción", disabled=audio is None and not state.get("ready"),
                             key=f"{key}:clear")
    if start or clear:
        editor.nlp_batch = None
        state.clear()
        state.update(prefix=prefix, epoch=epoch + 1)
        if start:
            if audio.size > MAX_BYTES:
                state["error"] = "AUDIO_TOO_LARGE"
            else:
                path = os.environ.get("VIGILANCIA_VOSK_MODEL_DIR") or DEFAULT_MODEL_DIR
                with st.spinner("Transcribiendo en este equipo…"):
                    result = transcribe_audio(audio.getvalue(), path)
                if result["status"] == "ok":
                    state.update(ready=True, warnings=result["warnings"])
                    st.session_state[f"{prefix}:voice:{epoch + 1}:text"] = result["text"]
                else:
                    state["error"] = result["error_code"]
        st.rerun()

    if not state.get("ready"):
        return None
    text = st.text_area("Transcripción para revisar", key=f"{key}:text")
    if state.get("confirmed_text") != text:
        state.pop("confirmed_text", None)
        editor.nlp_batch = None
    if st.button("Confirmar transcripción", disabled=not text.strip(), key=f"{key}:confirm"):
        state["confirmed_text"] = text
    if state.get("confirmed_text") == text:
        st.caption("Transcripción confirmada para extracción.")
        return text
    return None
