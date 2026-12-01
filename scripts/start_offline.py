"""Inicia Streamlit solo en loopback desde el entorno local del paquete."""

import argparse
import os
import signal
import socket
import subprocess
from time import monotonic, sleep
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

from check_environment import DEFAULT_DB, ROOT
from setup_offline import child_environment

HOST = "127.0.0.1"


def ensure_port_free(port):
    try:
        with socket.socket() as check:
            # Permite reiniciar tras cerrar conexiones sin aceptar un listener activo.
            check.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            check.bind((HOST, port))
    except OSError as exc:
        raise ValueError(f"Puerto {port} no disponible en {HOST}. Seleccione otro con --port.") from exc


def wait_for_server(process, url, timeout=25):
    opener = build_opener(ProxyHandler({}))
    deadline = monotonic() + timeout
    while monotonic() < deadline and process.poll() is None:
        try:
            with opener.open(url + "/_stcore/health", timeout=0.5) as response:
                if response.read(20).strip() == b"ok" and process.poll() is None:
                    return
        except (OSError, URLError):
            sleep(0.15)
    raise ValueError("El servidor no confirmó el arranque. Consulte los mensajes de Streamlit.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--venv", default=".venv")
    parser.add_argument("--port", type=int, default=8501)
    parser.add_argument("--database", default=os.environ.get("VIGILANCIA_DB", DEFAULT_DB))
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port debe estar entre 1 y 65535")
    python = ROOT / args.venv / "bin/python"
    if not python.is_file():
        parser.exit(1, f"Falta el entorno en {python.parent.parent}. Ejecute setup_offline.py.\n")
    database = ROOT / args.database
    env = child_environment() | {"PYTHONNOUSERSITE": "1", "VIGILANCIA_DB": str(database.resolve())}
    url = f"http://{HOST}:{args.port}"
    child = None
    previous = None
    try:
        ensure_port_free(args.port)
        child = subprocess.Popen([str(python), "-m", "streamlit", "run", str(ROOT / "app/app.py"),
                                  "--server.address", HOST, "--server.port", str(args.port),
                                  "--server.headless", "true", "--server.enableXsrfProtection", "true",
                                  "--browser.gatherUsageStats", "false"],
                                 cwd=ROOT, env=env, start_new_session=True)
        previous = signal.signal(signal.SIGTERM, lambda *_: child.terminate())
        wait_for_server(child, url)
        print(f"Aplicación disponible en {url}. Ctrl+C para cerrar.", flush=True)
        status = child.wait()
        if status:
            parser.exit(1, f"Streamlit terminó con código {status}.\n")
    except KeyboardInterrupt:
        print("\nCerrando el servidor local.", flush=True)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Arranque sin confirmar: {exc}\n")
    finally:
        if previous is not None:
            signal.signal(signal.SIGTERM, previous)
        if child is not None and child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    main()
