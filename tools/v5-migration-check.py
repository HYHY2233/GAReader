"""Forward/reverse/forward migration drill on a new baseline restore only."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import launcher


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    args = parser.parse_args()
    data = args.data_dir.resolve()
    if not data.is_relative_to((ROOT / "test-runs").resolve()) or data.exists():
        raise RuntimeError("A new test-runs directory is required.")
    launcher.restore_data(args.archive.resolve(), data)
    files = {p.relative_to(data).as_posix(): launcher.sha(p) for p in (data / "papers").rglob("*") if p.is_file()}
    connection = sqlite3.connect(data / "db.sqlite3")
    columns = {table: [r[1] for r in connection.execute("PRAGMA table_info(" + table + ")")]
               for table in ["library_paper", "library_paperrevision", "auth_user", "library_comment", "library_rating", "library_annotationanchor"]}
    old = {table: sorted(connection.execute("SELECT " + ",".join(cols) + " FROM " + table).fetchall(), key=repr)
           for table, cols in columns.items()}
    connection.close()
    launcher.init_django(data)
    from django.core.management import call_command
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor
    from library.models import Paper
    report = {"time": datetime.now(timezone.utc).isoformat(), "checks": []}
    for target in ["0005", "0003", "0005"]:
        call_command("migrate", "library", target, interactive=False, verbosity=0)
        with sqlite3.connect((data / "db.sqlite3").as_uri() + "?mode=ro", uri=True) as verifier:
            for table, cols in columns.items():
                rows = verifier.execute("SELECT " + ",".join(cols) + " FROM " + table).fetchall()
                assert sorted(rows, key=repr) == old[table], table
        assert all(launcher.sha(data / name) == digest for name, digest in files.items())
        report["checks"].append({"target": target, "status": "PASS", "original_rows_and_files_unchanged": True})
    # Simulate only the format discriminator in this disposable copy, then undo
    # it. This tests the reverse guard, not a fabricated completed publication.
    paper = Paper.objects.first()
    paper.content_format = "gareader.article-1.0"
    paper.save(update_fields=["content_format"])
    try:
        try:
            call_command("migrate", "library", "0003", interactive=False, verbosity=0)
        except RuntimeError as error:
            assert "v5" in str(error)
        else:
            raise AssertionError("Unsafe reversal was not blocked.")
        executor = MigrationExecutor(connection)
        assert ("library", "0005_existing_source_identity") in executor.loader.applied_migrations
        report["checks"].append({"name": "new-format guard stops before destructive reversal", "status": "PASS"})
    finally:
        paper.content_format = "legacy-html"
        paper.save(update_fields=["content_format"])
    launcher.verify_data(data)
    (ROOT / "evidence/v5/migration.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("PASS forward / reverse / forward, preservation, and v5 reverse guard")


if __name__ == "__main__":
    main()
