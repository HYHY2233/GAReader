"""End-to-end replica checks on an isolated synthetic paper via real HTTP."""
import argparse
from contextlib import contextmanager
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import secrets
import sys
import threading
import urllib.parse
import urllib.request
import uuid
from wsgiref.simple_server import make_server, WSGIRequestHandler

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/"app")]


class Quiet(WSGIRequestHandler):
    def log_message(self,*args): pass


@contextmanager
def browser(meta):
    from config.wsgi import application
    server=make_server("127.0.0.1",0,application,handler_class=Quiet)
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    base=f"http://127.0.0.1:{server.server_port}"
    jar=CookieJar()
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPCookieProcessor(jar))
    def request(path,method="GET",payload=None,form=False):
        data=(urllib.parse.urlencode(payload).encode() if form else json.dumps(payload).encode()) if payload is not None else None
        headers={}
        if data is not None:
            headers["Content-Type"]="application/x-www-form-urlencoded" if form else "application/json"
            headers["X-CSRFToken"]=next(c.value for c in jar if c.name.startswith("pl_csrf_"))
        req=urllib.request.Request(base+path,data,headers,method=method)
        with opener.open(req,timeout=10) as resp:
            return resp.status,json.load(resp) if "application/json" in resp.headers.get("Content-Type","") else resp.read()
    try:
        request("/login/")
        request("/login/","POST",{"username":"mirror_test_reader","password":meta["password"]},True)
        yield request
    finally:
        server.shutdown();server.server_close();thread.join()


def seed(data):
    from launcher import configure
    if data.exists():raise ValueError("Test directory must be new")
    configure(data)
    import django
    django.setup()
    from django.core.management import call_command
    from django.contrib.auth.models import User
    from library.tests import MINI
    from library.article import load_article
    from library.storage import write_bundle,publish
    from library.revisions import manifest_for
    call_command("migrate",interactive=False,verbosity=0)
    password=secrets.token_urlsafe(30)
    user=User.objects.create_user("mirror_test_reader",password=password)
    raw=MINI.replace("Test paper","GAReader replication acceptance paper").encode()
    article=load_article(raw)
    folder=data/"staging"/uuid.uuid4().hex
    write_bundle(folder,article,raw)
    paper=publish(folder,article,{"title_en":article["title_en"],"title_zh":article["title_zh"]},[],user=user)
    revision=paper.current_revision
    representation=manifest_for(revision)["representations"]["p-p1::zh::0"]
    src={"revision_id":str(revision.id),"created_view":"zh","source_language":"zh","kind":"text","segments":[{"unit_id":"p-p1","representation_id":"p-p1::zh::0","quote":representation["text"][0:4],"start":0,"end":4,"text_hash":representation["text_hash"],"normalization_version":"nfc-whitespace-v1"}]}
    meta={"paper":str(paper.pk),"source":src,"password":password}
    with browser(meta) as call:
        code,res=call(f"/api/papers/{paper.pk}/annotations/","POST",{"body":"shared baseline","source":src,"request_key":str(uuid.uuid4())})
        assert code==201
        meta["baseline"]=res["id"]
        meta["version"]=res["version"]
    (data/"acceptance.json").write_text(json.dumps(meta),encoding="utf-8")
    print("Synthetic paper and baseline annotation created over HTTP")


def action(data,mode,site):
    import django
    django.setup()
    meta=json.loads((data/"acceptance.json").read_text(encoding="utf-8"))
    base="/api/papers/"+meta["paper"]+"/"
    if mode=="publish":
        from library.test_annotations import fixture_pdf
        from library.tests import MINI
        from library.storage import write_bundle,publish
        from library.article import load_article
        from django.contrib.auth.models import User
        raw=MINI.replace("Test paper","Synthetic PDF sync check").encode()
        pdf=fixture_pdf();article=load_article(raw,pdf=pdf)
        folder=data/"staging"/uuid.uuid4().hex
        write_bundle(folder,article,raw,pdf)
        paper=publish(folder,article,{"title_en":article["title_en"],"title_zh":article["title_zh"]},[],user=User.objects.get(username="mirror_test_reader"))
        print("New test paper published",paper.pk)
    with browser(meta) as call:
        if mode=="publish":
            code,_=call(base+"annotations/","POST",{"body":"priority during upload","source":meta["source"],"request_key":str(uuid.uuid5(uuid.UUID(meta["paper"]),"ahead"))})
            assert code==201
        if mode=="resolve":
            thread=next(x for x in call(base+"annotations/?view=both")[1]["threads"] if x["id"]==meta["baseline"])
            assert len(thread["conflicts"])==2
            call(base+f"comments/{thread['id']}/","PATCH",{"version":thread["version"],"body":"merged office and cloud texts"})
        if mode=="filecheck":
            from library.models import Paper
            from library.test_annotations import fixture_pdf
            from library.revisions import revision_dir
            import hashlib
            papers=[p for p in Paper.objects.all() if str(p.pk)!=meta["paper"]]
            assert len(papers)==1
            paper=papers[0];expected=hashlib.sha256(fixture_pdf()).hexdigest()
            code,content=call(f"/api/papers/{paper.pk}/revisions/{paper.current_revision_id}/pdf/")
            assert code==200 and hashlib.sha256(content).hexdigest()==expected
            print("Published PDF retrieved over HTTP; SHA-256",expected)
        if mode=="edit":
            msg={"body":"independent "+site,"source":meta["source"],"request_key":str(uuid.uuid5(uuid.UUID(meta["paper"]),site))}
            status,created=call(base+"annotations/","POST",msg)
            again,duplicate=call(base+"annotations/","POST",msg)
            assert status==201 and again==200 and created["id"]==duplicate["id"]
            call(base+f"comments/{meta['baseline']}/","PATCH",{"version":meta["version"],"body":"changed in "+site})
        res=call(base+"annotations/?view=both")[1]
        rows=sorted([{"id":x["id"],"body":x["body"],"variants":sorted(x.get("conflicts",[])),"version":x["version"]} for x in res["threads"]],key=lambda x:x["id"])
        if mode=="edit":
            assert len(rows)==2 and {x["body"] for x in rows}=={"independent "+site,"changed in "+site}
        if mode=="verify":
            assert len(rows)==3
            assert {x["body"] for x in rows if x["id"]!=meta["baseline"]}=={"independent office","independent cloud"}
            baseline=next(x for x in rows if x["id"]==meta["baseline"])
            assert baseline["variants"]==["changed in cloud","changed in office"]
        if mode=="resolved":
            row=next(r for r in rows if r["id"]==meta["baseline"])
            assert row["body"]=="merged office and cloud texts" and not row["variants"]
        if mode in ("priority","filecheck"):
            assert len([r for r in rows if r["body"]=="priority during upload"])==1
            from library.models import Paper
            assert Paper.objects.count()==(1 if mode=="priority" else 2)
        print(json.dumps(rows))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("mode",choices=["seed","edit","verify","inspect","resolve","resolved","publish","priority","filecheck"])
    p.add_argument("data",type=Path)
    p.add_argument("--site",choices=["office","cloud"])
    a=p.parse_args()
    data=a.data.resolve()
    if a.mode!="seed" and not (data/"acceptance.json").is_file():raise SystemExit("Isolated acceptance data required")
    os.environ.update(PAPER_LIBRARY_DATA=str(data),DJANGO_SETTINGS_MODULE="config.settings")
    if a.mode=="seed":seed(data)
    else:action(data,a.mode,a.site)
