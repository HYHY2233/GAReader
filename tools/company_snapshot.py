"""Create a verified local recovery point without stopping the reader."""
import argparse
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timedelta
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from launcher import sha, verify_data


def retain(vault):
    now=datetime.now()
    keep={}
    for folder in sorted(vault.glob("snapshot-*"),reverse=True):
        if folder.is_symlink() or not (folder/"manifest.json").is_file():continue
        try:stamp=datetime.strptime(folder.name,"snapshot-%Y%m%d-%H%M%S")
        except ValueError:continue
        age=now-stamp
        bucket=("hour",stamp.strftime("%Y%m%d%H")) if age<timedelta(days=1) else ("day",stamp.date()) if age<timedelta(days=8) else ("week",stamp.isocalendar()[:2]) if age<timedelta(weeks=5) else None
        if bucket is not None and bucket not in keep:
            keep[bucket]=folder
            continue
        if folder.resolve().parent!=vault.resolve():raise ValueError("Invalid recovery path")
        if (folder/".keep").exists():continue
        shutil.rmtree(folder)


def snapshot(data, vault):
    if not (data / "db.sqlite3").is_file() or vault.is_relative_to(data):
        raise ValueError("Invalid source or destination")
    vault.mkdir(parents=True, exist_ok=True)
    previous = sorted(vault.glob("snapshot-*/manifest.json"))
    index = {}
    if previous:
        index = json.loads(previous[-1].read_text(encoding="utf-8"))["files"]
    with tempfile.TemporaryDirectory(dir=vault) as temporary:
        work = Path(temporary) / "snapshot"
        work.mkdir()
        with closing(sqlite3.connect((data / "db.sqlite3").as_uri() + "?mode=ro", uri=True)) as src, closing(sqlite3.connect(work / "db.sqlite3")) as dst:
            src.backup(dst, pages=256)
        hashes = {}
        roots = [data / n for n in ("papers", "batches", "staging", "local.json", "public-entrance.json", "replica.json")]
        for root in roots:
            if not root.exists():
                continue
            for src in root.rglob("*") if root.is_dir() else [root]:
                if src.is_symlink() or not src.is_file():
                    continue
                rel = src.relative_to(data).as_posix()
                dest = work / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                digest = sha(src)
                if previous and index.get(rel) == digest:
                    old_file = previous[-1].parent / rel
                    if old_file.is_file() and sha(old_file) == digest:
                        os.link(old_file, dest)
                if not dest.exists():
                    shutil.copyfile(src, dest)
                    if sha(dest) != digest:
                        raise RuntimeError("File changed during backup: " + rel)
                hashes[rel] = digest
        for name in ("papers", "staging", "batches", "logs"):
            (work / name).mkdir(exist_ok=True)
        verify_data(work)
        hashes["db.sqlite3"] = sha(work / "db.sqlite3")
        (work / "manifest.json").write_text(json.dumps({"files":hashes}, ensure_ascii=False), encoding="utf-8")
        name = "snapshot-" + time.strftime("%Y%m%d-%H%M%S")
        work.rename(vault / name)
        print(vault / name, flush=True)
        retain(vault)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("data", type=Path)
    parser.add_argument("vault", type=Path)
    args = parser.parse_args()
    snapshot(args.data.resolve(), args.vault.resolve())
