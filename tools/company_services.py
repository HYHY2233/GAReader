"""Run company reader services and schedule local recovery points under the Windows user."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import portalocker

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/"var"
LOG=DATA/"logs"
PYTHON=ROOT/".venv"/"Scripts"/"python.exe"
TLS=ROOT.parent/"GAReader-transport"/"tls"


def listening(host,port):
    try:
        with socket.create_connection((host,port),timeout=0.5):return True
    except OSError:return False


def launch(name,args):
    path=LOG/(name+".log")
    if path.exists() and path.stat().st_size>2*1024*1024:
        os.replace(path,path.with_suffix(".log.1"))
    with path.open("ab",buffering=0) as output:
        env=dict(os.environ,PYTHONUTF8="1",PYTHONUNBUFFERED="1")
        return subprocess.Popen([str(PYTHON),"-B",*map(str,args)],cwd=ROOT,env=env,
            stdin=subprocess.DEVNULL,stdout=output,stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW)


def run():
    cfg=json.loads((DATA/"local.json").read_text(encoding="utf-8"))
    host=cfg["lan_address"]
    children={}
    vault=ROOT/"backups"/"replica-history"
    snapshots=list(vault.glob("snapshot-*/manifest.json"))
    next_backup=max((f.stat().st_mtime for f in snapshots),default=0)+3600
    next_audit=time.time()+60
    try:
        while True:
            job=children.get("audit")
            if job is not None and job.poll() is not None:
                next_audit=time.time()+300
                del children["audit"]
            if time.time()>=next_audit and "audit" not in children:
                children["audit"]=launch("audit",["tools/replica_link.py","audit",DATA,"--peer-config",DATA/"replica.json"])
            for name,cmd,addr,port in [
                ("reader",["launcher.py","start","--data-dir",DATA,"--port","8000"],"127.0.0.1",8000),
                ("https",["tools/https_reader.py","--data",DATA,"--tls",TLS,"--bind",host],host,443),
                ("replica",["tools/replica_link.py","watch",DATA,"--peer-config",DATA/"replica.json"],None,None)
            ]:
                proc=children.get(name)
                if proc is not None and proc.poll() is None:continue
                if addr and listening(addr,port):continue
                children[name]=launch(name,cmd)
            backup=children.get("backup")
            if backup is not None and backup.poll() is not None:
                next_backup=time.time()+(3600 if backup.returncode==0 else 120)
                del children["backup"]
            if time.time()>=next_backup and "backup" not in children:
                children["backup"]=launch("backup",["tools/company_snapshot.py",DATA,vault])
            time.sleep(3)
    finally:
        for proc in children.values():
            if proc.poll() is None:proc.terminate()


if __name__=="__main__":
    LOG.mkdir(exist_ok=True)
    try:
        with portalocker.Lock(str(DATA/".replica-services.lock"),mode="a+b",timeout=0):run()
    except portalocker.exceptions.AlreadyLocked:pass
