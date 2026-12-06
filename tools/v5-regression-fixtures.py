"""Prepare source-backed regression fixtures only in the v5 isolated database."""
import copy
import json
from pathlib import Path
import shutil
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import launcher


def main():
    data = ROOT / "test-runs/v5/workflow-01"
    launcher.init_django(data)
    from django.test import Client
    from django.contrib.auth.models import User
    from django.core.files.uploadedfile import SimpleUploadedFile
    from library.models import Paper, Preparation, Comment
    from library.revisions import manifest_for, pdf_for
    from library.anchors import validate_source, project
    from library.pdf_index import quads_for
    from library.result_packages import kit

    owner = User.objects.get(username="v5_workflow")
    client = Client(HTTP_HOST="localhost")
    client.force_login(owner)
    group = Comment.objects.get(user=owner, body="v5 mixed fixture 0")
    result = {"groups": {"paper": str(group.paper_id), "thread": group.pk}}
    for paper in Paper.objects.filter(content_format="legacy-html").select_related("current_revision"):
        revision = paper.current_revision
        manifest, pdf = manifest_for(revision), pdf_for(revision)
        choices = {}
        for rep in manifest["representations"].values():
            if rep["language"] != "en" or len(rep["text"]) < 60 or rep.get("contains_math"):
                continue
            raw = {"revision_id": str(revision.id), "created_view": "en", "source_language": "en", "kind": "text",
                   "segments": [{"unit_id": rep["unit_id"], "representation_id": rep["id"], "start": 0,
                                 "end": len(rep["text"]), "quote": rep["text"], "text_hash": rep["text_hash"],
                                 "normalization_version": rep["normalization_version"]}]}
            source = validate_source(raw, revision, manifest, pdf)
            precisions = {p["precision"] for p in project(source, manifest, manifest, pdf, "pdf")}
            if precisions in ({"exact"}, {"block"}):
                choices.setdefault(next(iter(precisions)), source)
            if len(choices) == 2:
                mixed = dict(source, segments=[choices["exact"]["segments"][0], choices["block"]["segments"][0]])
                mixed["segments"].sort(key=lambda s: manifest["units"][s["unit_id"]]["order"])
                mixed = validate_source(mixed, revision, manifest, pdf)
                result["mixed"] = {"paper": str(paper.id), "source": mixed,
                                   "expected": project(mixed, manifest, manifest, pdf, "pdf")}
                break
        if "mixed" in result:
            segments = []
            for page in pdf["pages"][:2]:
                start, end = 0, min(45, len(page["text"]))
                segments.append({"page_index": page["page_index"], "quote": page["text"][start:end],
                                 "quads": quads_for(page, start, end)})
            cross = {"revision_id": str(revision.id), "created_view": "pdf", "source_language": "en",
                     "kind": "pdf_text", "coordinate_system": "pdf-user-space",
                     "pdf_sha256": manifest["pdf_sha256"], "segments": segments}
            result["cross_page"] = {"paper": str(paper.id), "source": validate_source(cross, revision, manifest, pdf)}
            break
    assert "mixed" in result, "The preserved real PDF must supply exact and block segments."

    extras = json.loads((ROOT / "evidence/v5/extra-flows.json").read_text(encoding="utf-8"))
    paper = Paper.objects.get(pk=extras["papers"]["scan"]["paper"])
    old_revision = paper.current_revision
    manifest, pdf = manifest_for(old_revision), pdf_for(old_revision)
    rep = next(r for r in manifest["representations"].values() if manifest["units"][r["unit_id"]]["kind"] == "paragraph")
    source = {"revision_id": str(old_revision.id), "created_view": "zh", "source_language": "zh-CN", "kind": "text",
              "segments": [{"unit_id": rep["unit_id"], "representation_id": rep["id"], "start": 0, "end": 18,
                            "quote": rep["text"][:18], "text_hash": rep["text_hash"],
                            "normalization_version": manifest["normalization_version"]}]}
    created = client.post(f"/api/papers/{paper.id}/annotations/",
                          json.dumps({"body": "v5 old revision source fixture", "request_key": str(uuid.uuid4()), "source": source}),
                          content_type="application/json")
    assert created.status_code == 201, created.content
    result["old_revision"] = {"paper": str(paper.id), "old_revision": str(old_revision.id), "thread": created.json()["id"]}
    folder = ROOT / "test-runs/v5/scan-revision"
    shutil.copytree(ROOT / "test-runs/v5/ocr-blind/result", folder)
    article = json.loads((folder / "article.json").read_text(encoding="utf-8"))
    old_ids = [u["id"] for u in article["units"]]
    article["units"].append({"id": "acceptance-editorial", "kind": "note",
                            "text": {"source": [{"t": "text", "value": "隔离验收附注：本条用于检查内容修订和旧批注回源。"}], "zh": None},
                            "source_refs": [], "provenance": "editorial"})
    (folder / "article.json").write_text(json.dumps(article, ensure_ascii=False), encoding="utf-8")
    kit.build(folder)
    output = folder.with_suffix(".gareader.zip")
    kit.pack(folder, output)
    response = client.post("/upload/result/", {"result": SimpleUploadedFile(output.name, output.read_bytes())})
    prep = Preparation.objects.filter(owner=owner, kind="result").latest("created_at")
    assert prep.state == "ready", prep.validation
    metadata = {k: prep.metadata.get(k) or "" for k in ["title_en", "title_zh", "authors", "year", "note", "source_url"]}
    metadata.update(categories=list(paper.categories.values_list("id", flat=True)),
                    tags=list(paper.tags.values_list("id", flat=True)), confirm="on", revision_target=str(paper.pk))
    published = client.post(response.url, metadata)
    assert published.status_code == 302, published.content[:500]
    before_time = paper.created_at
    paper.refresh_from_db()
    assert paper.created_at == before_time and paper.current_revision_id != old_revision.id
    new_manifest = manifest_for(paper.current_revision)
    assert set(manifest["units"]).issubset(new_manifest["units"])
    result["old_revision"].update(new_revision=str(paper.current_revision_id), preserved_unit_ids=old_ids)
    result["extras"] = extras["papers"]
    result["time"] = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()
    (data / "regression-fixtures.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Prepared real mixed, two-page PDF and preserved old-revision sources.")


if __name__ == "__main__":
    main()
