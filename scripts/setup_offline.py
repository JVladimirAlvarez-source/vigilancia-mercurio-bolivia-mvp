"""Crea un entorno nuevo y lo instala exclusivamente desde el wheelhouse local."""

import argparse
import os
import subprocess
import sys

from check_environment import DEFAULT_DB, ROOT, check_package, check_platform


def child_environment():
    return {key: value for key, value in os.environ.items()
            if key not in {"PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--venv", default=".venv", help="Ruta nueva, relativa al paquete o absoluta.")
    parser.add_argument("--database", default=DEFAULT_DB)
    args = parser.parse_args()
    target = ROOT / args.venv
    try:
        check_platform()
        manifest = check_package()
        if target.is_symlink():
            raise ValueError("El destino del entorno es un enlace.")
        target.mkdir(mode=0o700, parents=False, exist_ok=False)
        print(f"Integridad verificada en {len(manifest['files'])} archivos. Creando {target}.", flush=True)
        env = child_environment() | {"PYTHONNOUSERSITE": "1", "PIP_CONFIG_FILE": os.devnull}
        # EnvBuilder ejecuta ensurepip local, que forma parte de CPython.
        subprocess.run([sys.executable, "-I", "-m", "venv", str(target)], cwd=ROOT, env=env, check=True)
        python = target.resolve() / "bin/python"
        run = [str(python), "-I", "-m", "pip", "--isolated", "--disable-pip-version-check"]
        subprocess.run([*run, "install", "--no-index", "--no-cache-dir", "--only-binary=:all:", "--require-hashes",
                        "--find-links", str(ROOT / "wheelhouse"), "-r", str(ROOT / "requirements-lock.txt")],
                       cwd=ROOT, env=env, check=True)
        subprocess.run([*run, "check"], cwd=ROOT, env=env, check=True)
        subprocess.run([str(python), str(ROOT / "scripts/check_environment.py"), "--runtime",
                        "--database", args.database], cwd=ROOT, env=env, check=True)
    except FileExistsError:
        parser.exit(1, f"El destino ya existe: {target}. Use --venv con un nombre nuevo.\n")
    except (KeyError, OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Instalación sin confirmar: {exc}. Se conservan la base previa y cualquier entorno existente.\n")
    print("Instalación offline verificada.")


if __name__ == "__main__":
    main()
