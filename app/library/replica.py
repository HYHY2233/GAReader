"""SQLite change capture and idempotent two-site replay. Only installed replicas use it."""
import hashlib
import json
import secrets
import sqlite3
import uuid
from pathlib import Path

NATURAL = {
    "library_rating": ("paper_id","user_id","dimension"),
    "library_paperreaction": ("paper_id","user_id"),
    "library_commentreaction": ("comment_id","user_id"),
    "library_papertagdecision": ("paper_id","tag_id"),
    "library_paper_tags": ("paper_id","tag_id"),
    "library_paper_categories": ("paper_id","category_id"),
    "auth_user_groups": ("user_id","group_id"),
    "auth_user_user_permissions": ("user_id","permission_id"),
    "auth_group_permissions": ("group_id","permission_id"),
    "library_candidatetagbinding": ("vocabulary","candidate_id"),
}
EXCLUDE = {"library_batchitem","library_batchjob","library_preparation","auth_permission"}
def table_keys(db):
    result = {}
    for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'"):
        if name in EXCLUDE or not (name.startswith(("library_", "auth_")) or name == "django_session"):
            continue
        cols = list(db.execute(f'PRAGMA table_info("{name}")'))
        result[name] = (tuple(c[1] for c in cols), NATURAL.get(name, tuple(c[1] for c in cols if c[5])))
    return result

def connect(path):
    db = sqlite3.connect(path, timeout=25, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.create_function('replica_txn',0,lambda:uuid.uuid4().hex)
    db.execute("PRAGMA foreign_keys=ON")
    return db

def init(db, site):
    if site not in ("office","cloud"):
        raise ValueError("Unknown site")
    db.executescript("""
      CREATE TABLE IF NOT EXISTS replica_state(singleton INTEGER PRIMARY KEY CHECK(singleton=1),site TEXT NOT NULL, received INTEGER NOT NULL DEFAULT 0,clock INTEGER NOT NULL DEFAULT 0,applying INTEGER NOT NULL DEFAULT 0);
      CREATE TABLE IF NOT EXISTS replica_log(seq INTEGER PRIMARY KEY AUTOINCREMENT,txn TEXT NOT NULL, seen INTEGER NOT NULL,clock INTEGER NOT NULL,tbl TEXT NOT NULL,key TEXT NOT NULL,prior TEXT,data TEXT);
      CREATE INDEX IF NOT EXISTS replica_lookup ON replica_log(tbl,key,seq);
      CREATE TABLE IF NOT EXISTS replica_ahead(seq INTEGER PRIMARY KEY,tbl TEXT NOT NULL,key TEXT NOT NULL);
      CREATE INDEX IF NOT EXISTS replica_ahead_row ON replica_ahead(tbl,key,seq);
      CREATE TABLE IF NOT EXISTS replica_conflict(comment_id INTEGER NOT NULL,origin TEXT NOT NULL,seq INTEGER NOT NULL,body TEXT NOT NULL,PRIMARY KEY(comment_id,origin,seq));
    """)
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute("INSERT OR IGNORE INTO replica_state(singleton,site) VALUES(1,?)",(site,))
        if db.execute("SELECT site FROM replica_state").fetchone()[0] != site:
            raise ValueError("Wrong database origin")
        for name,(columns,keys) in table_keys(db).items():
            for op in ("INSERT","UPDATE","DELETE"):
                alias = "OLD" if op=="DELETE" else "NEW"
                key = "json_array("+",".join(f'{alias}."{k}"' for k in keys)+")"
                def obj(prefix):
                    pairs=",".join(f"'{c}',{prefix}.\"{c}\"" for c in columns)
                    return "json_object("+pairs+")"
                prior = "NULL" if op=="INSERT" else obj("OLD")
                after = "NULL" if op=="DELETE" else obj("NEW")
                db.execute(f'DROP TRIGGER IF EXISTS replica_{name}_{op}')
                db.execute(f"""CREATE TRIGGER replica_{name}_{op} AFTER {op} ON "{name}"
                    WHEN (SELECT applying FROM replica_state WHERE singleton=1)=0 BEGIN
                    UPDATE replica_state SET clock=clock+1 WHERE singleton=1;
                    INSERT INTO replica_log(txn,seen,clock,tbl,key,prior,data)
                    SELECT replica_txn(),max(received,coalesce((SELECT max(seq) FROM replica_ahead WHERE tbl='{name}' AND key={key}),0)),clock,'{name}',{key},{prior},{after} FROM replica_state WHERE singleton=1;
                    END""")
        db.commit()
    except BaseException:
        db.rollback()
        raise

def django_setup():
    from django.apps import apps
    from django.conf import settings
    from django.db import connections, models
    from django.db.backends.signals import connection_created
    config=settings.DATA_DIR/"replica.json"
    if not config.is_file():
        return
    def assign_identity(sender,instance,**kwargs):
        if not instance._state.adding:return
        attr={"library_tag":"normalized_name","library_category":"name","auth_group":"name"}[sender._meta.db_table]
        value=getattr(instance,attr)
        if value:instance.pk=named_id(sender._meta.db_table,value)
    from django.db.models.signals import pre_save
    for label in ("library.Tag","library.Category","auth.Group"):
        pre_save.connect(assign_identity,sender=apps.get_model(label),weak=False,dispatch_uid="replica.id."+label)
    def set_functions(sender=None,connection=None,**kwargs):
        def txn():
            blocks=connection.atomic_blocks
            if blocks:
                outer=blocks[0]
                if not hasattr(outer,"replica_group"):
                    outer.replica_group=uuid.uuid4().hex
                return outer.replica_group
            return uuid.uuid4().hex
        connection.connection.create_function("replica_txn",0,txn)
    connection_created.connect(set_functions,weak=False,dispatch_uid="gareader.replica.txn")
    for conn in connections.all(initialized_only=True):
        if conn.connection is not None:
            set_functions(connection=conn)
    # Keep existing PKs; new integer identities fit exactly in browser Numbers.
    for model in apps.get_models(include_auto_created=True):
        table=model._meta.db_table
        pk=model._meta.pk
        if table.startswith(("library_","auth_")) and table not in EXCLUDE and isinstance(pk,models.AutoField):
            pk.default=random_id
            pk.__dict__.pop("_get_default",None)

def office_registration():
    from django.conf import settings
    options=settings.DATA_DIR/"replica.json"
    return options.is_file() and json.loads(options.read_text(encoding="utf-8"))["site"]=="office"


def register_user(form):
    from django.conf import settings
    from django.db import IntegrityError,transaction
    config=settings.DATA_DIR/"replica.json"
    if not config.is_file():return form.save()
    options=json.loads(config.read_text(encoding="utf-8"))
    if options["site"]!="office":return form.save()
    from contextlib import closing
    import sys
    tools_dir=str(Path(__file__).resolve().parents[2]/"tools")
    if tools_dir not in sys.path:sys.path.insert(0,tools_dir)
    from replica_link import Peer
    user=form.save(commit=False)
    try:
        with closing(Peer(options["command"])) as peer:
            pk=peer.register(user.username,user.first_name,user.password)
    except (OSError, RuntimeError, ValueError) as exc:raise ConnectionError("Registration authority unavailable") from exc
    if pk is None:raise IntegrityError("Name already used")
    with transaction.atomic():
        existing=type(user).objects.filter(pk=pk).first()
        if existing:
            if existing.username!=user.username or existing.password!=user.password:raise IntegrityError("Inconsistent account identity")
            return existing
        user.pk=pk
        user.save(force_insert=True)
        return user

def random_id():
    return secrets.randbelow(2**51) + 2**51

def named_id(*parts):
    raw=json.dumps(parts,ensure_ascii=False,separators=(",",":")).encode()
    return (int.from_bytes(hashlib.sha256(raw).digest()[:8],"big") % 2**51) + 2**51

def head(db):
    s=db.execute("SELECT site,received,clock FROM replica_state").fetchone()
    return dict(s)

def export(db, after, limit=128):
    rows=list(db.execute("SELECT * FROM replica_log WHERE seq>? ORDER BY seq LIMIT ?",(after,limit)))
    if rows:
        tail=rows[-1]
        for extra in db.execute("SELECT * FROM replica_log WHERE seq>? ORDER BY seq",(tail["seq"],)):
            if extra["txn"]!=tail["txn"]:break
            rows.append(extra)
    return [dict(r) for r in rows]

def changes(old,new):
    if new is None:
        return {}
    return {k:v for k,v in new.items() if old is None or old.get(k)!=v}

def unpack(value):
    return json.loads(value) if value is not None else None

def apply(db, origin, events, early=False):
    tables=table_keys(db)
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute("PRAGMA defer_foreign_keys=ON")
        state=head(db)
        if origin not in {"cloud","office"} or origin==state["site"]:
            raise ValueError("Unexpected peer")
        latest=state["received"]
        clock=state["clock"]
        db.execute("UPDATE replica_state SET applying=1")
        for e in events:
            if e["seq"]<=latest:
                continue
            if not early and e["seq"]!=latest+1:
                raise ValueError("Non-contiguous change stream")
            already=db.execute("SELECT 1 FROM replica_ahead WHERE seq=?",(e["seq"],)).fetchone()
            if not already:
                apply_row(db,tables,state["site"],origin,e)
            if early:
                db.execute("INSERT OR IGNORE INTO replica_ahead VALUES(?,?,?)",(e["seq"],e["tbl"],e["key"]))
            else:
                latest=e["seq"]
                if already:db.execute("DELETE FROM replica_ahead WHERE seq=?",(latest,))
            clock=max(clock,e["clock"])
        db.execute("UPDATE replica_state SET applying=0,received=?,clock=?",(latest,clock))
        db.commit()
        return latest
    except BaseException:
        db.rollback()
        raise

def apply_row(db,tables,site,origin,e):
    table=e["tbl"]
    columns,keys=tables[table]
    old,new=unpack(e["prior"]),unpack(e["data"])
    key=unpack(e["key"])
    where=" AND ".join(f'"{k}"=?' for k in keys)
    found=db.execute(f'SELECT * FROM "{table}" WHERE {where}',key).fetchone()
    local=list(db.execute("SELECT * FROM replica_log WHERE tbl=? AND key=? AND seq>? ORDER BY seq",(table,e["key"],e["seen"])))
    rank=(e["clock"],origin)
    if new is None:
        # A concurrent delete wins for sessions, grants and membership removal.
        if found:
            db.execute(f'DELETE FROM "{table}" WHERE {where}',key)
        return
    if set(new)!=set(columns):
        raise ValueError("Schema mismatch for "+table)
    if not found:
        if any(r["data"] is None for r in local):
            return
        fields=[c for c in columns if not (table in NATURAL and c=="id")]
        db.execute(f'INSERT INTO "{table}" ('+",".join('"'+c+'"' for c in fields)+") VALUES ("+",".join("?" for _ in fields)+")",[new[c] for c in fields])
        return
    current=dict(found)
    modified=changes(old,new)
    contenders={}
    for r in local:
        prior,data=unpack(r["prior"]),unpack(r["data"])
        for field in changes(prior,data):
            contenders[field]=(r,prior,data)
    patch={}
    comment=table=="library_comment"
    for field,value in modified.items():
        if field in keys or field=="id":
            continue
        candidate=contenders.get(field)
        if comment and field=="version" and old is not None:
            patch[field]=current[field]+max(0,value-old[field])
            continue
        if candidate:
            r,prior,data=candidate
            if comment and field=="body" and current[field]!=value:
                for src,seq,body in ((site,r["seq"],data[field]),(origin,e["seq"],value)):
                    if body:
                        db.execute("INSERT OR IGNORE INTO replica_conflict VALUES(?,?,?,?)",(key[0],src,seq,body))
            if field in {"deleted","hidden","visible","is_active"}:
                deny=field in {"deleted","hidden"}
                patch[field]=int(bool(value or current[field]) if deny else bool(value and current[field]))
                continue
            if rank<(r["clock"],site):
                continue
        patch[field]=value
    if comment:
        if patch.get("deleted",current["deleted"]):
            patch["body"]=""
        editing=old is not None and new["version"]>old["version"] and new["edited"] and not new["deleted"] and new["hidden"]==old["hidden"]
        if editing and "body" not in contenders:
            db.execute("DELETE FROM replica_conflict WHERE comment_id=?",(key[0],))
    if patch:
        setters=",".join(f'"{f}"=?' for f in patch)
        db.execute(f'UPDATE "{table}" SET {setters} WHERE {where}',[*patch.values(),*key])
