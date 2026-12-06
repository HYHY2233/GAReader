"""One-time bootstrap of the office replica from its existing database under the instance lock."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys
import tarfile
import tempfile
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/"app")]
from launcher import exclusive,sha,verify_data
from library import replica

def main():
    transport=Path.home()/"GAReader-transport"
    data=ROOT/"var"
    options=json.loads((transport/"office-options.json").read_text(encoding="utf-8"))
    if options["site"]!="office":raise ValueError("Invalid replica site")
    seed=Path(sys.argv[1])
    reference=json.loads((seed/"manifest.json").read_text(encoding="utf-8"))["files"]
    with exclusive(data), tempfile.TemporaryDirectory(dir=transport) as temp:
        tmp=Path(temp)
        verify_data(data)
        if (data/"replica.json").exists():raise RuntimeError("Already initialized; refusing to replace replica")
        for file in ["public-entrance.json"]:
            p=data/file
            if p.exists() and json.loads(p.read_text(encoding="utf-8"))!={"host":"gareader.space"}:
                raise RuntimeError("Different public hostname configured")
        with closing(replica.connect(data/"db.sqlite3")) as source:
            replica.init(source,"office")
            if source.execute("select count(*) from replica_log").fetchone()[0]:raise RuntimeError("Existing changes require incremental recovery")
            with closing(sqlite3.connect(tmp/"db.sqlite3")) as target:
                source.backup(target)
                target.execute("update replica_state set site='cloud'")
                target.commit()
        (data/"public-entrance.json").write_text('{"host":"gareader.space"}',encoding="utf-8")
        (data/"replica.json").write_text(json.dumps(options),encoding="utf-8")
        bundle=transport/"cutover.tar.gz"
        with tarfile.open(bundle,"w:gz") as out:
            out.add(tmp/"db.sqlite3","db.sqlite3")
            for name in ("papers","batches","staging"):
                for src in (data/name).rglob("*"):
                    if src.is_file() and not src.is_symlink():
                        rel=src.relative_to(data).as_posix()
                        if reference.get(rel)!=sha(src):out.add(src,rel)
        print("Office initialized; cloud cutover archive bytes",bundle.stat().st_size)


if __name__=="__main__":main()
