"""Prepare an extracted GAReader migration on the destination Windows server."""
import os
from pathlib import Path
import platform
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "var"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"


def run(*args, env=None):
    subprocess.run(args, cwd=ROOT, env=env, check=True)


def main():
    if (os.name != "nt" or sys.implementation.name != "cpython"
            or sys.version_info[:2] != (3, 12) or sys.maxsize <= 2**32
            or platform.machine().lower() not in {"amd64", "x86_64"}):
        raise SystemExit("Use 64-bit CPython 3.12 for Windows x64.")
    if not (DATA / "db.sqlite3").is_file() or not (DATA / "papers").is_dir():
        raise SystemExit("The migration data is incomplete. Extract the full ZIP into a new directory.")
    if not PYTHON.exists():
        run(sys.executable, "-m", "venv", ROOT / ".venv")
    env = dict(os.environ, PAPER_LIBRARY_DATA=str(DATA), PYTHONUTF8="1",
               PIP_DISABLE_PIP_VERSION_CHECK="1", PYTHONNOUSERSITE="1")
    run(PYTHON, "-m", "pip", "--isolated", "install", "--no-index", "--find-links",
        ROOT / "wheels", "-r", ROOT / "requirements.lock", env=env)
    run(PYTHON, "-m", "pip", "check", env=env)
    from launcher import configure
    configure(DATA)
    run(PYTHON, ROOT / "app" / "manage.py", "migrate", "--check", env=env)
    run(PYTHON, ROOT / "app" / "manage.py", "collectstatic", "--noinput", "--verbosity", "0", env=env)
    print("Ready. Start from this directory: .venv\\Scripts\\python.exe launcher.py start --data-dir var")


if __name__ == "__main__":
    main()
