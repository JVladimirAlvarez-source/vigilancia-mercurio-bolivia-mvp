"""Controles de empaquetado, puertos y confirmación previa de voz."""

from hashlib import sha256
import json
from pathlib import Path
import socket
import subprocess
import sys
import tomllib

import pytest

from app.capture import SESSION
from scripts.check_environment import check_package
from test_capture import click, run, screen
from test_nlp_integration import named
from test_speech import speech_assets
from test_speech_integration import origin, upload

ROOT = Path(__file__).resolve().parents[1]


def _fixture_package(path, files):
    checksums = []
    entries = []
    for name, content in files.items():
        target = path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        digest = sha256(content).hexdigest()
        checksums.append(f"{digest}  {name}")
        entries.append({"path": name, "bytes": len(content), "sha256": digest})
    manifest = json.dumps({"files": entries}).encode()
    (path / "RELEASE_MANIFEST.json").write_bytes(manifest)
    checksums.append(f"{sha256(manifest).hexdigest()}  RELEASE_MANIFEST.json")
    (path / "SHA256SUMS").write_text("\n".join(checksums) + "\n")


def _package(path):
    files = {p: p.encode() for p in (
        "requirements-lock.txt", "models/manifest.json", ".streamlit/config.toml",
        "scripts/setup_offline.py", "scripts/start_offline.py", "scripts/check_environment.py",
        "wheelhouse/test.whl", "app/app.py",
    )}
    _fixture_package(path, files)


def test_verify_package_rejects_tampering_and_extra_code(tmp_path):
    _package(tmp_path)
    assert len(check_package(tmp_path)["files"]) == 8
    injected = tmp_path / "app/injected.py"
    injected.write_text("unexpected")
    with pytest.raises(ValueError, match="fuera del inventario"):
        check_package(tmp_path)
    injected.unlink()
    wheel = tmp_path / "wheelhouse/test.whl"
    wheel.write_bytes(b"changed")
    with pytest.raises(ValueError, match="alterado"):
        check_package(tmp_path)
    wheel.unlink()
    wheel.symlink_to(tmp_path / "app/app.py")
    with pytest.raises(ValueError, match="enlace"):
        check_package(tmp_path)


def test_local_configuration_and_occupied_port(tmp_path):
    config = tomllib.loads((ROOT / ".streamlit/config.toml").read_text())
    assert config["server"]["address"] == "127.0.0.1"
    assert config["server"]["enableXsrfProtection"]
    assert config["browser"]["gatherUsageStats"] is False
    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen()
        port = occupied.getsockname()[1]
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts/start_offline.py"),
             "--venv", sys.prefix, "--port", str(port)],
            cwd=tmp_path, capture_output=True, text=True, timeout=10,
        )
    assert result.returncode == 1 and f"Puerto {port} no disponible" in result.stderr


def test_port_can_restart_after_closing_an_active_connection():
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        with socket.create_connection(("127.0.0.1", port)) as client:
            active, _ = listener.accept()
            active.close()
            assert client.recv(1) == b""
    subprocess.run(
        [sys.executable, "-c", "import sys; from start_offline import ensure_port_free; "
         "ensure_port_free(int(sys.argv[1]))", str(port)],
        cwd=ROOT / "scripts", check=True, timeout=10,
    )

def test_voice_confirmation_invalidated_by_edited_text_and_new_audio(tmp_path, speech_assets, monkeypatch):
    model, clips = speech_assets
    monkeypatch.setenv("VIGILANCIA_VOSK_MODEL_DIR", str(model))
    at = origin(screen(tmp_path / "confirmation.db"), "Voz")
    upload(at, (clips / "cantidad.wav").read_bytes())
    click(at, "Transcribir audio")
    assert named(at, "button", "Extraer propuestas").disabled
    assert any(all(token in message.value for token in ("negaciones", "cantidades", "términos clínicos"))
               for message in at.warning)
    click(at, "Confirmar transcripción")
    click(at, "Extraer propuestas")
    assert at.session_state[SESSION].nlp_batch
    named(at, "text_area", "Transcripción para revisar").set_value("Niega tos.")
    run(at)
    assert named(at, "button", "Extraer propuestas").disabled
    assert at.session_state[SESSION].nlp_batch is None
    click(at, "Confirmar transcripción")
    click(at, "Extraer propuestas")
    assert at.session_state[SESSION].nlp_batch
    at.file_uploader[0].set_value(("nueva.wav", (clips / "edad.wav").read_bytes(), "audio/wav"))
    run(at)
    assert named(at, "button", "Extraer propuestas").disabled
    assert at.session_state[SESSION].nlp_batch is None
    assert not any(x.label == "Transcripción para revisar" for x in at.text_area)
