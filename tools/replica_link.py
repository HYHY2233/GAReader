"""Two-peer replication over a restricted SSH command. Protocol messages never contain credentials in logs."""
import argparse
import base64
from contextlib import closing
import hashlib
from functools import lru_cache
from itertools import groupby
import sqlite3
import json
import os
from pathlib import Path, PurePosixPath
import ssl
import subprocess
import tempfile
import sys
import time
import uuid

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"app"))
from library import replica
CHUNK=1024*1024


def paper_path(data, name):
    parts=PurePosixPath(name).parts
    if not parts or str(uuid.UUID(parts[0]))!=parts[0] or any(
        not p or p in (".","..") or any(c in p for c in "\\:\x00") or p.endswith(("."," ")) for p in name.split("/")
    ):
        raise ValueError("Invalid paper path")
    base=(data/"papers").resolve()
    path=base.joinpath(*parts)
    if not path.resolve().is_relative_to(base) or any(p.is_symlink() for p in (path,*path.parents) if p!=base):
        raise ValueError("Invalid file location")
    return path


@lru_cache(maxsize=16000)
def cached_digest(path,size,modified_ns):
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()


def digest(path):
    st=path.stat()
    return cached_digest(path,st.st_size,st.st_mtime_ns)


class Endpoint:
    def __init__(self,data):
        self.data=data
        self.db=replica.connect(data/"db.sqlite3")
        self.db.create_function("replica_txn",0,lambda:uuid.uuid4().hex)
        self.scratch=data/"replica-transfer"
    def close(self): self.db.close()
    def status(self):
        state=replica.head(self.db)
        state["library_id"]=json.loads((self.data/"local.json").read_text(encoding="utf-8"))["instance_id"]
        state["last"]=self.db.execute("SELECT coalesce(max(seq),0) FROM replica_log").fetchone()[0]
        return state
    def priority(self,after):return replica.export(self.db,after,1024)
    def early(self,origin,events):
        if not all(e["tbl"] in FAST for e in events):raise ValueError("Unsupported early transaction")
        try:replica.apply(self.db,origin,events,early=True)
        except sqlite3.IntegrityError:return False
        return True
    def certificate(self,known):
        if self.data.resolve()!=Path("/var/lib/gareader/var") or self.status()["site"]!="cloud":
            raise ValueError("Certificate transfer is restricted to the production peer")
        tls=Path("/etc/gareader/tls")
        cert=(tls/"fullchain.pem").read_bytes()
        if hashlib.sha256(cert).hexdigest()==known:return None
        return [cert.decode("ascii"),(tls/"server.key").read_text(encoding="ascii")]
    def inventory(self):
        papers=[str(uuid.UUID(r[0])) for r in self.db.execute("select id from library_paper")]
        revs=[str(uuid.UUID(r[0]))+"/revisions/"+str(uuid.UUID(r[1])) for r in self.db.execute("select paper_id,id from library_paperrevision")]
        groups={}
        for name in papers+revs:
            path=paper_path(self.data,name)
            groups[name]=self.manifest(name,"/" in name) if path.is_dir() else []
        return groups
    def events(self,after): return replica.export(self.db,after)
    def apply(self,origin,events): return replica.apply(self.db,origin,events)
    def register(self,username,nickname,encoded_password):
        if self.status()["site"]!="cloud":raise ValueError("Wrong registration authority")
        os.environ["PAPER_LIBRARY_DATA"]=str(self.data)
        os.environ.setdefault("DJANGO_SETTINGS_MODULE","config.settings")
        import django
        django.setup()
        from django.contrib.auth.models import User
        from django.contrib.auth.hashers import identify_hasher
        from django.core.exceptions import ValidationError
        from django.db import transaction, IntegrityError
        if not isinstance(encoded_password,str) or len(encoded_password)>128 or username.casefold().startswith("guest_"):
            raise ValueError("Invalid registration")
        identify_hasher(encoded_password)
        with transaction.atomic():
            user=User(username=username,first_name=nickname,password=encoded_password)
            try:
                user.full_clean()
                user.save(force_insert=True)
            except (ValidationError,IntegrityError):return None
            return user.pk
    def manifest(self,name,recursive):
        root=paper_path(self.data,name)
        if not root.is_dir(): raise FileNotFoundError("Published paper directory missing")
        paths=root.rglob("*") if recursive else root.iterdir()
        return [[f.relative_to(self.data/"papers").as_posix(),f.stat().st_size,digest(f)] for f in sorted(paths) if f.is_file() and not f.is_symlink()]
    def next_offset(self,name,size,sha):
        target=paper_path(self.data,name)
        if not isinstance(sha,str) or len(sha)!=64 or any(c not in "0123456789abcdef" for c in sha):
            raise ValueError("Invalid SHA-256")
        if target.is_file():
            if target.stat().st_size!=size or digest(target)!=sha: raise ValueError("Immutable paper file mismatch")
            return -1
        self.scratch.mkdir(exist_ok=True)
        temp=self.partial(name,sha)
        return temp.stat().st_size if temp.exists() else 0
    def partial(self,name,sha):
        return self.scratch/(sha+"-"+hashlib.sha256(name.encode()).hexdigest())
    def read(self,name,offset):
        with paper_path(self.data,name).open("rb") as f:
            f.seek(offset)
            return base64.b64encode(f.read(CHUNK)).decode("ascii")
    def write(self,name,size,sha,offset,chunk):
        path=paper_path(self.data,name)
        if len(sha)!=64 or any(c not in "0123456789abcdef" for c in sha): raise ValueError("Invalid SHA-256")
        blob=base64.b64decode(chunk,validate=True)
        if len(blob)>CHUNK or not (0<=offset<=size<=2**32) or offset+len(blob)>size:
            raise ValueError("Invalid transfer bounds")
        temp=self.partial(name,sha)
        with temp.open("ab") as f:
            if f.tell()!=offset: raise ValueError("Transfer offset mismatch")
            f.write(blob)
        if offset+len(blob)==size:
            if digest(temp)!=sha:
                temp.unlink()
                raise ValueError("File digest mismatch")
            path.parent.mkdir(parents=True,exist_ok=True)
            try:
                os.link(temp,path)
            except FileExistsError:
                if path.stat().st_size!=size or digest(path)!=sha:
                    raise ValueError("Concurrent publication has different content")
            temp.unlink(missing_ok=True)
        return offset+len(blob)


FAST={"library_comment","library_annotationanchor","library_paperreaction","library_commentreaction","library_rating"}
METHODS=("certificate","priority","early","inventory","register","status","events","apply","manifest","next_offset","read","write")
def serve(endpoint):
    for line in sys.stdin.buffer:
        try:
            method,args=json.loads(line)
            if method not in METHODS: raise ValueError("Unknown method")
            value=getattr(endpoint,method)(*args)
            answer={"value":value}
        except Exception as exc:
            answer={"error":type(exc).__name__+": "+str(exc)[:260]}
        sys.stdout.buffer.write(json.dumps(answer,ensure_ascii=True,separators=(",",":")).encode()+b"\n")
        sys.stdout.buffer.flush()


class Peer:
    def __init__(self,argv):
        self.process=subprocess.Popen(argv,stdin=subprocess.PIPE,stdout=subprocess.PIPE)
    def call(self,method,*args):
        self.process.stdin.write(json.dumps([method,args],ensure_ascii=True,separators=(",",":")).encode()+b"\n")
        self.process.stdin.flush()
        line=self.process.stdout.readline()
        if not line: raise ConnectionError("SSH connection closed")
        result=json.loads(line)
        if "error" in result: raise RuntimeError(result["error"])
        return result["value"]
    def __getattr__(self,name):
        if name in METHODS: return lambda *args:self.call(name,*args)
        raise AttributeError(name)
    def close(self):
        self.process.stdin.close()
        try: self.process.wait(timeout=3)
        except subprocess.TimeoutExpired: self.process.kill();self.process.wait()
        self.process.stdout.close()


def paper_sets(events):
    work=set()
    for event in events:
        if event["prior"] is not None or event["data"] is None:continue
        row=json.loads(event["data"])
        if event["tbl"]=="library_paper":
            work.add((str(uuid.UUID(row["id"])),False))
        if event["tbl"]=="library_paperrevision":
            work.add((str(uuid.UUID(row["paper_id"]))+"/revisions/"+str(uuid.UUID(row["id"])),True))
    return sorted(work)


def priority(source,target,origin,after):
    rows=source.priority(after)
    blocked=set()
    for _,group in groupby(rows,key=lambda e:e["txn"]):
        group=list(group)
        keys={(r["tbl"],r["key"]) for r in group}
        if keys & blocked or any(r["tbl"] not in FAST for r in group):
            blocked.update(keys)
            continue
        if not target.early(origin,group):blocked.update(keys)


def copy_file(source,target,name,size,sha,tick=None):
    offset=target.next_offset(name,size,sha)
    if offset<0:return
    while True:
        block=source.read(name,offset)
        if not block and offset<size:raise IOError("Source was truncated")
        offset=target.write(name,size,sha,offset,block)
        if tick:tick()
        if offset==size:return


def sync_certificate(peer):
    tls=ROOT.parent/"GAReader-transport"/"tls"
    known=digest(tls/"fullchain.pem") if (tls/"fullchain.pem").exists() else ""
    bundle=peer.certificate(known)
    if bundle is None:return
    with tempfile.TemporaryDirectory(dir=tls) as tmp:
        cert=Path(tmp)/"fullchain.pem"; key=Path(tmp)/"server.key"
        cert.write_bytes(bundle[0].encode("ascii"));key.write_bytes(bundle[1].encode("ascii"))
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(str(cert),str(key))
        os.replace(key,tls/"server.key");os.replace(cert,tls/"fullchain.pem")


def audit(left,right):
    local=left.inventory();remote=right.inventory()
    for group in local.keys() & remote.keys():
        a={n:(size,h) for n,size,h in local[group]}
        b={n:(size,h) for n,size,h in remote[group]}
        for n in a.keys() & b.keys():
            if a[n]!=b[n]:raise ValueError("Published attachment mismatch: "+n)
        for n in a.keys()-b.keys():copy_file(left,right,n,*a[n])
        for n in b.keys()-a.keys():copy_file(right,left,n,*b[n])


def exchange(source,target,source_site,after,tick=None):
    rows=source.events(after)
    if not rows:return 0
    for root,recursive in paper_sets(rows):
        for name,size,sha in source.manifest(root,recursive):
            copy_file(source,target,name,size,sha,tick)
    target.apply(source_site,rows)
    return len(rows)


def cycle(local,peer):
    left=local.status()
    right=peer.status()
    if left["site"]==right["site"]:raise ValueError("Duplicate replica identity")
    if left["library_id"]!=right["library_id"]:raise ValueError("Different libraries")
    if left["received"]>right["last"] or right["received"]>left["last"]:raise ValueError("A replica was restored behind its peer; reconciliation required")
    last_tick=time.monotonic()
    def tick():
        nonlocal last_tick
        if time.monotonic()-last_tick>=2:
            priority(local,peer,left["site"],right["received"])
            priority(peer,local,right["site"],left["received"])
            last_tick=time.monotonic()
    received=exchange(peer,local,right["site"],left["received"],tick)
    sent=exchange(local,peer,left["site"],right["received"],tick)
    return sent+received


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=["init","serve","once","watch","audit"])
    parser.add_argument("data",type=Path)
    parser.add_argument("--site",choices=["office","cloud"])
    parser.add_argument("--peer-config",type=Path)
    args=parser.parse_args()
    data=args.data.resolve()
    if args.mode=="init":
        if not (data/"db.sqlite3").is_file():raise ValueError("Database missing")
        with closing(replica.connect(data/"db.sqlite3")) as db:replica.init(db,args.site)
        return
    if args.mode=="serve":
        with closing(Endpoint(data)) as endpoint:serve(endpoint)
        return
    argv=json.loads(args.peer_config.read_text(encoding="utf-8"))["command"]
    while True:
        try:
            with closing(Endpoint(data)) as local, closing(Peer(argv)) as peer:
                if args.mode=="audit":
                    if local.status()["library_id"]!=peer.status()["library_id"]:raise ValueError("Different libraries")
                    if data==ROOT/'var' and local.status()['site']=='office':sync_certificate(peer)
                    audit(local,peer)
                    return
                while True:
                    count=cycle(local,peer)
                    if args.mode=="once" and not count:return
                    if not count:time.sleep(1)
        except (OSError,ValueError,RuntimeError) as exc:
            if args.mode in ("once","audit"):raise
            print(time.strftime("%FT%T"),type(exc).__name__,str(exc)[:250],file=sys.stderr,flush=True)
            time.sleep(5)


if __name__=="__main__":main()
