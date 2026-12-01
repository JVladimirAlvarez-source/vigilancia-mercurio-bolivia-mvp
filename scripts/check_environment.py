"""Verifica plataforma, inventario y componentes locales de la distribución."""

import argparse
from hashlib import file_digest
import json
from pathlib import Path, PurePosixPath
import platform
import sqlite3
import sys
import sysconfig

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = "data/local/vigilancia.db"


def resource_path(root, name):
    relative = PurePosixPath(name)
    if (relative.is_absolute() or not relative.parts or ".." in relative.parts
            or "\\" in name or relative.as_posix() != name):
        raise ValueError(f"Ruta no válida en inventario: {name!r}")
    path = root.joinpath(*relative.parts)
    for item in (path, *path.parents):
        if item == root:
            break
        if item.is_symlink():
            raise ValueError(f"El paquete contiene un enlace: {name!r}")
    return path


def integrity(path):
    with path.open("rb") as file:
        return file_digest(file, "sha256").hexdigest()


def check_platform():
    actual = (platform.system(), platform.machine(), platform.python_implementation(),
              sysconfig.get_config_var("SOABI"))
    expected = ("Linux", "x86_64", "CPython", "cpython-312-x86_64-linux-gnu")
    python_version = sys.version_info[:3]
    libc, version = platform.libc_ver()
    if (actual != expected or python_version[:2] != (3, 12) or python_version < (3, 12, 3)
            or libc != "glibc" or tuple(map(int, version.split("."))) < (2, 39)):
        raise ValueError(
            f"Plataforma incompatible: {actual}, Python {platform.python_version()}, {libc} {version}. "
            "Se requiere Linux x86_64, CPython 3.12.3 o posterior dentro de 3.12, "
            "y glibc 2.39 o posterior. Consulte INSTALL.md."
        )
    if sqlite3.sqlite_version_info < (3, 37, 0):
        raise ValueError("SQLite 3.37 o posterior es necesario.")


def check_package(root=ROOT):
    manifest_path = resource_path(root, "RELEASE_MANIFEST.json")
    sums_path = resource_path(root, "SHA256SUMS")
    lines = sums_path.read_text(encoding="utf-8").splitlines()
    checksums = {}
    for line in lines:
        digest, separator, name = line.partition("  ")
        if (not separator or name in checksums or len(digest) != 64
                or any(ch not in "0123456789abcdef" for ch in digest)):
            raise ValueError("SHA256SUMS contiene una línea inválida o duplicada.")
        checksums[name] = digest
    if checksums.pop("RELEASE_MANIFEST.json", None) != integrity(manifest_path):
        raise ValueError("Huella del manifiesto de distribución incorrecta.")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = manifest["files"]
    inventory = {entry["path"]: entry["sha256"] for entry in entries}
    required = {"requirements-lock.txt", "models/manifest.json", ".streamlit/config.toml",
                "scripts/setup_offline.py", "scripts/start_offline.py", "scripts/check_environment.py"}
    if len(inventory) != len(entries) or inventory != checksums or not required <= inventory.keys():
        raise ValueError("El manifiesto y SHA256SUMS deben enumerar los mismos archivos requeridos.")
    for entry in entries:
        name = entry["path"]
        path = resource_path(root, name)
        if not path.is_file() or path.stat().st_size != entry["bytes"] or integrity(path) != entry["sha256"]:
            raise ValueError(f"Archivo ausente o alterado: {name}")
    # Los directorios ejecutables o de instalación no admiten archivos extras.
    for directory in ("app", "src", "config", "models", "scripts", "wheelhouse", ".streamlit"):
        for path in (root / directory).rglob("*"):
            if path.is_dir() and not path.is_symlink():
                continue
            relative = path.relative_to(root)
            if ("__pycache__" in relative.parts and path.suffix == ".pyc" and not path.is_symlink()):
                continue
            if relative.as_posix() not in inventory:
                raise ValueError(f"Archivo ejecutable o de instalación fuera del inventario: {relative}")
    if not list((root / "wheelhouse").glob("*.whl")):
        raise ValueError("El wheelhouse está vacío.")
    return manifest


def check_runtime(database=None):
    sys.path.insert(0, str(ROOT))
    from app.capture_contract import CAPTURE_SCHEMA
    from app.nlp_engine import extract_entities
    from app.storage import Storage
    from app.territorial import optimize_routes
    from app.voice_engine import DEFAULT_MODEL_DIR, transcribe_audio
    from src.inference import load_artifacts

    loaded = load_artifacts(ROOT / "models")
    if len(loaded["m1"]) != 5:
        raise ValueError("No se cargaron los cinco modelos M1.")
    print("Backend v2 y cinco modelos M1: PASS")
    proposals = extract_entities("Niega tos.", CAPTURE_SCHEMA, "nlp_text")
    if len(proposals) != 1 or proposals[0]["proposed_value"] != 0:
        raise ValueError("La comprobación de NLP no devolvió la negación esperada.")
    print("NLP local: PASS")
    voice = transcribe_audio((ROOT / "data/demo/audio/cantidad.wav").read_bytes(), DEFAULT_MODEL_DIR)
    if voice["status"] != "ok":
        raise ValueError(f"Vosk local: {voice['error_code']}")
    print(f"Vosk local, modelo {voice['model_version']}: PASS")
    depot = {"latitude": -15.0, "longitude": -65.0}
    node = depot | {"community_id": "FIC-SMOKE", "estimated_visits": 1, "georeferenced": True}
    plan = optimize_routes([node], depot, [{"vehicle_id": "FIC", "capacity_patients": 1}], None,
                           {"service_minutes_per_patient": 5, "time_limit_seconds": 3})
    if plan["status"] != "success" or plan["assigned"] != 1:
        raise ValueError(f"OR-Tools local: {plan['status']}")
    print("OR-Tools local: PASS")
    if database is not None:
        path = ROOT / database
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        Storage(path).initialize_database()
        print(f"SQLite inicializado o recuperado: {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", action="store_true", help="Ejecuta pruebas reales después de instalar.")
    parser.add_argument("--database", help="Inicializa la base explícitamente con --runtime.")
    args = parser.parse_args()
    if args.database and not args.runtime:
        parser.error("--database requiere --runtime")
    try:
        check_platform()
        manifest = check_package()
        print(f"Plataforma e integridad: PASS ({len(manifest['files'])} archivos)")
        if args.runtime:
            check_runtime(args.database)
    except (ImportError, KeyError, OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"Verificación sin confirmar: {exc}\n")


if __name__ == "__main__":
    main()
