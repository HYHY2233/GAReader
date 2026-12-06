"""Compare an additive v5 upgrade to a stopped pre-upgrade backup, read-only."""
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


def ident(name):
    return '"' + name.replace('"', '""') + '"'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    data = args.data_dir.resolve()
    report = {"time": datetime.now(timezone.utc).isoformat(), "status": "PASS", "tables": []}
    with launcher.exclusive(data), ZipFile(args.archive) as archive:
        before = sqlite3.connect(":memory:")
        before.deserialize(archive.read("db.sqlite3"))
        after = sqlite3.connect((data / "db.sqlite3").as_uri() + "?mode=ro", uri=True)
        tables = [r[0] for r in before.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        current = {r[0] for r in after.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert set(tables).issubset(current), "An original table was removed."
        for table in tables:
            columns = [r[1] for r in before.execute("PRAGMA table_info(" + ident(table) + ")")]
            query = "SELECT " + ",".join(map(ident, columns)) + " FROM " + ident(table)
            old = sorted(before.execute(query).fetchall(), key=repr)
            new = sorted(after.execute(query).fetchall(), key=repr)
            if table == "sqlite_sequence":
                assert all(dict(new).get(name, 0) >= count for name, count in old)
            elif table in {"django_migrations", "django_content_type", "auth_permission"}:
                assert all(row in new for row in old), table + " lost an original row"
            else:
                assert old == new, table + " original data changed"
            report["tables"].append({"name": table, "before": len(old), "after": len(new), "original_values_unchanged": True})
        report["added_tables"] = sorted(current - set(tables))
        assert set(report["added_tables"]).issubset({"library_preparation"})
        if "library_preparation" in current:
            assert after.execute("SELECT COUNT(*) FROM library_preparation").fetchone()[0] == 0
        files = 0
        for name in archive.namelist():
            if not name.startswith("papers/") or name.endswith("/"):
                continue
            path = (data / name).resolve()
            assert path.is_relative_to(data)
            assert hashlib.sha256(archive.read(name)).digest() == hashlib.sha256(path.read_bytes()).digest(), name
            files += 1
        report["unchanged_paper_files"] = files
        report["papers"] = after.execute("SELECT COUNT(*) FROM library_paper").fetchone()[0]
        report["revisions"] = after.execute("SELECT COUNT(*) FROM library_paperrevision").fetchone()[0]
        before.close(); after.close()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: report[key] for key in ["status", "papers", "revisions", "unchanged_paper_files", "added_tables"]}))


if __name__ == "__main__":
    main()
