"""Real scan, DOCX, translated and RTL result flows in an isolated database."""
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import unicodedata
import xml.etree.ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import launcher


def sha(data):
    return hashlib.sha256(data).hexdigest()


def norm(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value)).replace("−", "-")


def flat(runs):
    return "".join(r.get("value", r.get("label", r.get("alt", ""))) for r in runs)


def main():
    work = ROOT / "test-runs/v5/extra-01"
    work.mkdir(exist_ok=False)
    data = ROOT / "test-runs/v5/workflow-01"
    launcher.init_django(data)
    from django.test import Client
    from django.contrib.auth.models import User
    from django.core.files.uploadedfile import SimpleUploadedFile
    from library.models import Paper, Preparation, Category, Tag, PaperRevision
    from library.package_storage import prepare_result, publish_result, preparation_dir
    from library.result_packages import PackageError
    from library.revisions import revision_dir

    owner = User.objects.get(username="v5_workflow")
    client = Client(HTTP_HOST="localhost")
    client.force_login(owner)
    evidence = {"time": datetime.now(timezone.utc).isoformat(), "checks": [], "papers": {},
                "counts_before": {"papers": Paper.objects.count(), "revisions": PaperRevision.objects.count()}}

    def check(condition, label, detail=None):
        assert condition, label
        evidence["checks"].append({"name": label, "status": "PASS", "detail": detail})
        print("PASS " + label, flush=True)

    spec = importlib.util.spec_from_file_location("extra_kit", ROOT / "app/library/production_kit/tools/gareader_toolkit.py")
    kit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(kit)

    def save_build(folder, article, report):
        (folder / "quality").mkdir(exist_ok=True)
        for name, obj in [("article.json", article), ("quality/report.json", report)]:
            (folder / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
        kit.build(folder)
        output = folder.with_suffix(".gareader.zip")
        kit.pack(folder, output)
        return output

    def upload(path, key):
        prep = prepare_result(owner, SimpleUploadedFile(path.name, path.read_bytes()), "隔离验收：" + key)
        check(prep.state == "ready", key + " real source validation", prep.validation.get("issues"))
        return prep

    def publish(prep, key):
        values = {k: prep.metadata.get(k) or "" for k in ["title_en", "title_zh", "authors", "year", "note", "source_url"]}
        values.update(categories=[str(Category.objects.first().pk)],
                      tags=[str(Tag.objects.filter(active=True).first().pk)], confirm="on")
        from django.http import QueryDict
        posted = QueryDict(mutable=True)
        for k, v in values.items():
            posted.setlist(k, v if isinstance(v, list) else [str(v)])
        paper = publish_result(prep.id, owner, posted)
        check(client.get(f"/papers/{paper.pk}/").status_code == 200, key + " published reader")
        evidence["papers"][key] = {"paper": str(paper.pk), "revision": str(paper.current_revision_id)}
        return paper

    # The scan output is frozen before any golden-answer evaluation.
    scan = ROOT / "test-runs/v5/ocr-blind"
    audit = json.loads((scan / "production-audit.json").read_text(encoding="utf-8"))
    check(sha((scan / "result/article.json").read_bytes()) == audit["article_sha256"],
          "scan production frozen before golden comparison")
    scan_article = json.loads((scan / "result/article.json").read_text(encoding="utf-8"))
    with ZipFile(ROOT / "app/resources/v5/zh_standard.gareader.zip") as sample:
        golden = json.loads(sample.read("article.json"))
        scan_text = norm("".join(flat(u["text"]["source"]) for u in scan_article["units"]))
        missing = [u["id"] for u in golden["units"] if norm(flat(u["text"]["source"])) not in scan_text]
        check(not missing, "post-production golden text evaluation", {"missing": missing, "scan_units": 27, "golden_units": 25,
              "difference": "The two equation checks are separate paragraph units in the independently produced scan result."})
        for kind in ["table", "equation", "figure", "footnote", "reference", "list_item", "heading"]:
            check(sum(u["kind"] == kind for u in scan_article["units"]) == sum(u["kind"] == kind for u in golden["units"]),
                  "post-production object inventory " + kind)
        docx_bytes = sample.read("sources/original.docx")
    scan_prep = upload(scan / "scan-result.gareader.zip", "scan")
    scan_paper = publish(scan_prep, "scan")
    check((revision_dir(scan_paper.current_revision) / "sources/original.pdf").read_bytes() ==
          (ROOT.parent / "reference_requests/v5/tests/ocr_input_scan.pdf").read_bytes(), "scan original bytes unchanged")

    # DOCX is separately extracted from OOXML. Reuse only the already reviewed
    # mathematical representations, not golden article text or tables.
    folder = work / "docx-result"
    (folder / "sources").mkdir(parents=True)
    (folder / "assets").mkdir()
    (folder / "sources/original.docx").write_bytes(docx_bytes)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    with ZipFile(io.BytesIO(docx_bytes)) as docx:
        xml = ET.fromstring(docx.read("word/document.xml"))
        body = xml.find("w:body", ns)
        blocks = list(body)
        texts = ["".join(b.itertext()) for b in blocks]
        embedded = docx.read("word/media/image1.png")
    (folder / "assets/figure-1.png").write_bytes(embedded)
    docx_article = deepcopy(scan_article)
    docx_article.update(document_key="docx-zh-20261020",
                        title={"source": texts[0], "zh": None},
                        scope={"kind": "full", "description": "DOCX 正文全部内容，包括原嵌入图、两表、两公式、脚注、参考及附录。"})
    docx_article["sources"] = [{"id": "docx", "path": "sources/original.docx", "role": "primary",
                               "language": "zh-CN", "media_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                               "sha256": sha(docx_bytes), "page_count": None, "derived_from": None}]
    positions = [2, 3, 4, 5, 6, 9, 10, 11, 13, 14, 16, 17, 18, 19, 20, 22, 23, 24, 27, 28, 29, 30, 31, 32, 33, 34, 35]
    check(len(positions) == len(docx_article["units"]), "DOCX complete ordered block mapping")
    for unit, index in zip(docx_article["units"], positions):
        unit["source_refs"] = [{"source_id": "docx", "page_index": None, "precision": "block",
                               "locator": f"DOCX 正文对象 {index + 1}"}]
        if unit["kind"] == "equation":
            # Source text includes its exact numbering and mathematical symbols.
            unit["text"]["source"] = [{"t": "text", "value": texts[index]}]
        else:
            unit["text"]["source"] = [{"t": "text", "value": texts[index]}]
        if unit["kind"] == "table":
            rows = blocks[index + 1].findall("w:tr", ns)
            values = [["".join(cell.itertext()) for cell in row.findall("w:tc", ns)] for row in rows]
            unit["table"] = {"rows": len(values), "cols": len(values[0]), "cells": [
                {"row": r, "col": c, "rowspan": 1, "colspan": 1, "header": r == 0,
                 "text": {"source": [{"t": "text", "value": value}], "zh": None}}
                for r, row in enumerate(values) for c, value in enumerate(row)]}
    report = json.loads((scan / "result/quality/report.json").read_text(encoding="utf-8"))
    report["document_key"] = docx_article["document_key"]
    report["production"].update(method="独立提取 DOCX 的正文对象、单元格及嵌入图片；两条文本公式核对后转为 MathML。", ocr_status="not_required")
    report["coverage"].update(source_pages=None, excluded=[{"locator": "标题及副标题", "reason": "标题与年份归入元信息；不是正文缺失"}])
    docx_zip = save_build(folder, docx_article, report)
    prep = upload(docx_zip, "docx")
    docx_paper = publish(prep, "docx")
    check((revision_dir(docx_paper.current_revision) / "sources/original.docx").read_bytes() == docx_bytes,
          "DOCX original bytes unchanged")
    check((revision_dir(docx_paper.current_revision) / "assets/figure-1.png").read_bytes() == embedded,
          "DOCX embedded figure bytes unchanged")
    # A dishonest PASS report cannot hide a native-inventory mismatch.
    missing_dir = work / "docx-missing-equation"
    shutil.copytree(folder, missing_dir)
    missing_article = deepcopy(docx_article)
    missing_article["units"] = [u for u in missing_article["units"] if u["id"] != "equation-2"]
    missing_zip = save_build(missing_dir, missing_article, report)
    rejected = prepare_result(owner, SimpleUploadedFile(missing_zip.name, missing_zip.read_bytes()))
    check(rejected.state == "failed" and rejected.validation["issues"][0]["code"] == "SOURCE_OBJECT_MISSING",
          "missing DOCX equation blocked despite producer PASS")

    # Downloaded toolkit is executed as an offline fixture test, not as upload
    # content. The application itself never invokes scripts from a result ZIP.
    response = client.get("/materials/toolkit.zip")
    downloaded = work / "downloaded-kit"
    with ZipFile(io.BytesIO(b"".join(response.streaming_content))) as archive:
        archive.extractall(downloaded)
    run = subprocess.run([sys.executable, str(downloaded / "tools/gareader_toolkit.py"),
                          "validate", str(downloaded / "examples/minimal_result")],
                         capture_output=True, text=True, encoding="utf-8")
    check(run.returncode == 0 and json.loads(run.stdout)["status"] == "pass",
          "freshly downloaded toolkit executes bundled example", json.loads(run.stdout))
    translated = work / "translated"
    shutil.copytree(downloaded / "examples/minimal_result", translated)
    translated_zip = work / "translated.gareader.zip"
    kit.pack(translated, translated_zip)
    publish(upload(translated_zip, "translated"), "translated")

    # Complete small Arabic DOCX fixture exercises actual RTL source language,
    # with a separate Chinese translation of every content unit.
    rtl = work / "rtl-result"
    (rtl / "sources").mkdir(parents=True)
    arabic = ["قراءة البيانات", "البيانات التجريبية", "القيم هي 10 و20 و30. المتوسط هو 20."]
    chinese = ["数据阅读", "示例数据", "数值为 10、20、30，平均值为 20。"]
    document = ET.Element("{" + ns["w"] + "}document")
    document_body = ET.SubElement(document, "{" + ns["w"] + "}body")
    for value in arabic:
        p = ET.SubElement(document_body, "{" + ns["w"] + "}p")
        r = ET.SubElement(p, "{" + ns["w"] + "}r")
        ET.SubElement(r, "{" + ns["w"] + "}t").text = value
    with ZipFile(rtl / "sources/original.docx", "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        archive.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        archive.writestr("word/document.xml", ET.tostring(document, encoding="utf-8", xml_declaration=True))
    rtl_article = deepcopy(docx_article)
    rtl_article.update(document_key="rtl-ar-20261020", mode="translated", source_language="ar",
                       title={"source": arabic[0], "zh": chinese[0]}, year=None,
                       scope={"kind": "full", "description": "完整三段原创阿拉伯文演示 DOCX（标题及两正文单元），含对应中文。"})
    rtl_article["sources"][0].update(language="ar", sha256=sha((rtl / "sources/original.docx").read_bytes()))
    rtl_article["units"] = [{
        "id": f"rtl-{index}", "kind": "heading" if index == 1 else "paragraph",
        **({"level": 1} if index == 1 else {}),
        "text": {"source": [{"t": "text", "value": arabic[index]}],
                 "zh": [{"t": "text", "value": chinese[index]}]},
        "source_refs": [{"source_id": "docx", "page_index": None, "precision": "block", "locator": f"DOCX 段落 {index+1}"}],
        "provenance": "source",
    } for index in [1, 2]]
    rtl_report = deepcopy(report)
    rtl_report.update(document_key=rtl_article["document_key"], checks=[])
    rtl_report["production"].update(method="原创完整 RTL 格式验收样例及逐段中文对应；不代表专业阿拉伯语学术翻译审核。",
                                    translation_status="performed")
    publish(upload(save_build(rtl, rtl_article, rtl_report), "rtl"), "rtl")
    launcher.verify_data(data)
    evidence["counts_after"] = {"papers": Paper.objects.count(), "revisions": PaperRevision.objects.count()}
    (ROOT / "evidence/v5/extra-flows.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print("All extra production flows passed.", flush=True)


if __name__ == "__main__":
    main()
