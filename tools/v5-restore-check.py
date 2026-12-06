"""Read-only backup/restore comparison; private browser credentials stay ignored."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import launcher


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--credentials-from", type=Path, required=True)
    args = parser.parse_args()
    data, credentials_from = args.data_dir.resolve(), args.credentials_from.resolve()
    assert data.is_relative_to(ROOT / "test-runs") and credentials_from.is_relative_to(ROOT / "test-runs")
    evidence = {"time": datetime.now(timezone.utc).isoformat(), "status": "PASS", "tables": {}}
    with launcher.exclusive(data), ZipFile(args.archive) as archive:
        launcher.verify_data(data)
        before = sqlite3.connect(":memory:")
        before.deserialize(archive.read("db.sqlite3"))
        after = sqlite3.connect((data / "db.sqlite3").as_uri() + "?mode=ro", uri=True)
        for (name,) in before.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall():
            query = 'SELECT * FROM "' + name.replace('"', '""') + '"'
            expected = sorted(before.execute(query).fetchall(), key=repr)
            actual = sorted(after.execute(query).fetchall(), key=repr)
            if name == "django_session":
                assert actual == [], "Restored sessions must be cleared."
                evidence["tables"][name] = {"before": len(expected), "after": 0, "reason": "Fresh instance requires login."}
            else:
                assert actual == expected, name
                evidence["tables"][name] = {"rows": len(actual), "values_unchanged": True}
        files = [name for name in archive.namelist() if name.startswith("papers/") and not name.endswith("/")]
        for name in files:
            target = (data / name).resolve()
            assert target.is_relative_to(data)
            assert hashlib.sha256(target.read_bytes()).digest() == hashlib.sha256(archive.read(name)).digest(), name
        evidence["unchanged_paper_files"] = len(files)
        evidence["papers"] = after.execute("SELECT COUNT(*) FROM library_paper").fetchone()[0]
        evidence["revisions"] = after.execute("SELECT COUNT(*) FROM library_paperrevision").fetchone()[0]
        before.close(); after.close()
        credentials = json.loads(credentials_from.read_text(encoding="utf-8"))
        instance = json.loads((data / "local.json").read_text(encoding="utf-8"))["instance_id"]
        assert instance != credentials["instance"]
        credentials["instance"] = instance
        (data / "browser-credentials.json").write_text(json.dumps(credentials), encoding="utf-8")
        evidence["new_instance"] = True
    (ROOT / "evidence/v5/full-restore.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    print(f"PASS restored {evidence['papers']} papers, {evidence['revisions']} revisions, {len(files)} identical files; sessions cleared.")


if __name__ == "__main__":
    main()
