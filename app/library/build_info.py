"""A startup-stable source fingerprint, with no data directory or secrets."""
from functools import lru_cache
import hashlib
from pathlib import Path


@lru_cache(maxsize=1)
def build_id():
    root = Path(__file__).resolve().parents[2]
    paths = {root / "launcher.py", root / "requirements.lock"}
    for directory in [root / "app/library", root / "app/config", root / "app/templates"]:
        paths.update(p for p in directory.rglob("*")
                     if p.is_file() and p.suffix in {".py", ".html", ".json", ".css", ".txt", ".md"})
    paths.update(p for p in (root / "app/static").iterdir() if p.suffix in {".js", ".css"})
    digest = hashlib.sha256()
    for path in sorted(paths):
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(path.read_bytes())
    return "v5-" + digest.hexdigest()[:12]
