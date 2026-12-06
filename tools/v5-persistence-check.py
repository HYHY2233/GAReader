"""Hash isolated persisted state before/after a real setup and restart."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "test-runs/v5/workflow-01"
PRIVATE = DATA / "persistence-before.json"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def snapshot():
    connection = sqlite3.connect((DATA / "db.sqlite3").as_uri() + "?mode=ro", uri=True)
    connection.execute("BEGIN")
    result = {"tables": {}, "files": {}, "config_sha256": digest((DATA / "local.json").read_bytes())}
    for (name,) in connection.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall():
        rows = sorted(connection.execute('SELECT * FROM "' + name.replace('"', '""') + '"').fetchall(), key=repr)
        result["tables"][name] = {"count": len(rows), "sha256": digest(json.dumps(rows, ensure_ascii=False, default=str).encode())}
    connection.close()
    result["files"] = {p.relative_to(DATA).as_posix(): digest(p.read_bytes()) for p in (DATA / "papers").rglob("*") if p.is_file()}
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["before", "after"])
    args = parser.parse_args()
    actual = snapshot()
    if args.action == "before":
        if PRIVATE.exists():
            raise RuntimeError("Do not overwrite the before snapshot.")
        PRIVATE.write_text(json.dumps(actual, ensure_ascii=False, indent=2), encoding="utf-8")
        print("Recorded private persistence snapshot.")
    else:
        expected = json.loads(PRIVATE.read_text(encoding="utf-8"))
        assert actual == expected, "Persisted state changed across setup/restart."
        public = {"time": datetime.now(timezone.utc).isoformat(), "status": "PASS",
                  "unchanged_files": len(actual["files"]), "unchanged_config": True,
                  "tables": {name: {"rows": record["count"], "values_unchanged": True}
                             for name, record in actual["tables"].items()}}
        (ROOT / "evidence/v5/persistence.json").write_text(json.dumps(public, ensure_ascii=False, indent=2), encoding="utf-8")
        print("PASS every stored table, published file and configuration unchanged after setup/restart")
