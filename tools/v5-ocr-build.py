"""Reproduce the scan-only acceptance specimen after visual OCR correction.

The text below was transcribed/corrected against the three rendered scan pages
on 2026-10-20. Neither the golden article nor the authoring DOCX is read here.
This is a documented acceptance fixture, NOT a general OCR converter.
"""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "test-runs/v5/ocr-blind"
SOURCE = ROOT.parent / "reference_requests/v5/tests/ocr_input_scan.pdf"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    raw = json.loads((WORK / "raw-ocr.json").read_text(encoding="utf-8"))
    assert raw["engine"] == "Windows.Media.Ocr" and len(raw["pages"]) == 3
    assert [len(p["lines"]) for p in raw["pages"]] == [38, 32, 37]
    assert digest(SOURCE) == "85730916eef16326c4711c7028e0703bd20e4f62847903a74d99935b4b7ff82e"
    for page in raw["pages"]:
        assert digest(WORK / page["image"]) == page["image_sha256"]
    folder = WORK / "result"
    folder.mkdir(exist_ok=False)
    for part in ["sources", "assets", "quality"]:
        (folder / part).mkdir()
    shutil.copyfile(SOURCE, folder / "sources/original.pdf")
    # Extract the existing chart pixels; no chart is redrawn or invented.
    subprocess.run([
        "pdftoppm", "-f", "2", "-l", "2", "-singlefile", "-r", "200",
        "-x", "190", "-y", "370", "-W", "1290", "-H", "555", "-png",
        str(SOURCE), str(folder / "assets/figure-1"),
    ], check=True, capture_output=True)
    units = []
    corrections = []

    def runs(text):
        return [{"t": "text", "value": text}]

    def add(uid, kind, text, page, lines, **extra):
        units.append({
            "id": uid, "kind": kind,
            "text": {"source": runs(text) if isinstance(text, str) else text, "zh": None},
            "source_refs": [{"source_id": "scan", "page_index": page - 1,
                             "locator": f"扫描原文件第 {page} 页，{uid}",
                             "precision": "page"}],
            "provenance": "source", **extra,
        })
        corrections.append({"unit_id": uid, "page": page, "ocr_line_indices": lines})

    def table(rows):
        return {"rows": len(rows), "cols": len(rows[0]), "cells": [
            {"row": r, "col": c, "rowspan": 1, "colspan": 1, "header": r == 0,
             "text": {"source": runs(value), "zh": None}}
            for r, row in enumerate(rows) for c, value in enumerate(row)
        ]}

    add("abstract-heading", "heading", "摘要", 1, [3], level=1)
    add("abstract", "paragraph",
        "本文是一份用于 GAReader 开发验收的原创中文格式示例，不是已发表科研论文，也不代表真实工厂运行数据。示例用一组明确给定的负荷读数，展示中文段落、数字与单位、表格、数学公式、图像、脚注、参考说明和附录的组织方式。标准化处理应恢复这些内容并保留来源位置，不应把正文改写为摘要，也不应为中文论文制造一份重复的“英文栏”。",
        1, [4, 5, 6, 7])
    add("section-1", "heading", "1　记录范围与示例数据", 1, [8], level=1)
    add("data-scope", "paragraph",
        "本例取五个离散时刻，负荷设定值依次为 100%、80%、60%、80% 和 100%。时刻只是演示序号的物理表达，不用于推断控制系统动态响应、装置能耗或经济性。表 1 中各数值由本示例直接定义，后续计算只检验这些演示数值之间的算术一致性。",
        1, [9, 10, 11])
    add("table-1", "table", "表 1　示意负荷读数（数据由本示例定义）",
        1, list(range(12, 31)), table=table([
            ["序号 i", "时刻 / h", "负荷 pᵢ / %"],
            ["1", "0", "100"], ["2", "1", "80"], ["3", "2", "60"],
            ["4", "3", "80"], ["5", "4", "100"],
        ]))
    add("mean-definition", "paragraph",
        "这五个读数的简单算术平均值为 84%。它只表示五个样本的平均，不是连续时间积分，也不是装置的年利用率。式（1）中 N 为样本数；pᵢ 为第 i 个负荷读数。",
        1, [31, 32])
    add("equation-1", "equation", "式（1）", 1, [33, 34, 35], label="(1)", math={
        "mathml": '<math xmlns="http://www.w3.org/1998/Math/MathML" display="block"><mrow><mover><mi>p</mi><mo>¯</mo></mover><mo>=</mo><mfrac><mn>1</mn><mi>N</mi></mfrac><munderover><mo>∑</mo><mrow><mi>i</mi><mo>=</mo><mn>1</mn></mrow><mi>N</mi></munderover><msub><mi>p</mi><mi>i</mi></msub></mrow></math>',
        "alt": "p 的算术平均值等于 1/N 乘以 i 从 1 到 N 的 pᵢ 之和",
        "latex": r"\bar{p}=\frac{1}{N}\sum_{i=1}^{N}p_i",
    })
    add("mean-check", "paragraph", "N = 5，故 p̄ = (100 + 80 + 60 + 80 + 100) / 5 = 84%。", 1, [36])
    add("section-2", "heading", "2　图形、公式与数值校对", 2, [1], level=1)
    add("figure-scope", "paragraph",
        "图 1 仅把表 1 中的五个点按顺序连接，不能据此推断未采样时刻的真实值。生成标准结果时应保留这张示意图的原图资源和中文图注，不应让 AI 重新绘制一个形状相近却数值不同的图。",
        2, [2, 3])
    add("figure-1", "figure", "图 1　示意负荷序列。圆点对应表 1 的五个读数；连接线仅作阅读引导，非真实装置数据。",
        2, list(range(4, 24)), asset={"path": "assets/figure-1.png",
        "alt": "从扫描原图提取：时刻 0、1、2、3、4 h 的负荷分别为 100%、80%、60%、80%、100%。"})
    add("deviation-definition", "paragraph",
        "以 100% 作为本例的参考负荷，式（2）定义相对偏差。第三个读数为 60%，代入后得到 −40%，其中负号不能在识别或排版时丢失。该式是示例自定义的检查量，不是对某种控制算法的性能评价。",
        2, [24, 25])
    add("equation-2", "equation", "式（2）", 2, [26, 27], label="(2)", math={
        "mathml": '<math xmlns="http://www.w3.org/1998/Math/MathML" display="block"><mrow><msub><mi>e</mi><mi>i</mi></msub><mo>=</mo><mfrac><mrow><msub><mi>p</mi><mi>i</mi></msub><mo>−</mo><msub><mi>p</mi><mtext>ref</mtext></msub></mrow><msub><mi>p</mi><mtext>ref</mtext></msub></mfrac><mo>×</mo><mn>100</mn><mo>%</mo></mrow></math>',
        "alt": "相对偏差 eᵢ 等于 (pᵢ − p_ref) 除以 p_ref 再乘 100%",
        "latex": r"e_i=\frac{p_i-p_{\mathrm{ref}}}{p_{\mathrm{ref}}}\times100\%",
    })
    add("deviation-check", "paragraph", "当 pᵢ = 60%、p_ref = 100% 时，eᵢ = −40%。", 2, [28])
    add("recognition-note", "note",
        "识别检查提示：本例中的 60%、−40%、pᵢ、p_ref 和式（2）编号是需要逐项保留的对象。遇到来源字迹无法确认时应标记疑点，不应根据上下文猜数。",
        2, [29, 30])
    add("section-3", "heading", "3　结构与定位核对", 3, [1], level=1)
    add("location-scope", "paragraph",
        "标准正文中的每个内容单元应有稳定标识。用户对本段几个中文字建立批注时，中文阅读页可以精确显示原选区；切到原始 PDF 后，只能按实际可核实的来源信息显示精确、段落或页级位置。没有坐标证据时，不能把“原 PDF 第 3 页”升级成精确的文字框。",
        3, [2, 3, 4])
    add("table-2", "table", "表 2　标准化结果的检查对象", 3, list(range(5, 21)), table=table([
        ["对象", "本例内容", "核对原则"], ["段落", "摘要和正文", "不漏段，不改写结论"],
        ["公式", "式（1）、式（2）", "保留结构、符号及编号"],
        ["图像", "图 1", "保留图像资源与图注"],
        ["表格", "表 1、表 2", "单元格对应，数值不串列"],
    ]))
    add("item-1", "list_item",
        "第一项：文字型 PDF 优先提取已有可靠文本；需要识别的扫描页或图像区域再安排 OCR。这里只规定本示例的处理要求，不声称已经执行 OCR。",
        3, [21, 22])
    add("item-2", "list_item",
        "第二项：保留原文件；结构化正文和搜索文本是派生内容。原文样式变化、OCR 纠偏或 PDF 缩放都不能改变来源文件身份。",
        3, [23, 24])
    add("item-3", "list_item",
        "第三项：格式检查通过、内容清点完成和人工学术复核是不同状态，应分别记录，不以一个绿色勾合并表示。",
        3, [25])
    add("footnote-1", "footnote",
        "注 1：p_ref 在本例中仅表示参考负荷变量。原文中的下标不能被误认成新的单独段落或作者姓名。", 3, [26])
    add("references-heading", "heading", "参考与来源说明", 3, [27], level=1)
    add("reference-1", "reference",
        "[1] GAReader 格式示例编写：《中文运行记录的结构化阅读示例》，2026。本次原创演示材料，无外部期刊、DOI 或真实试验来源。",
        3, [28, 30, 31, 29])
    add("reference-2", "reference",
        "[2] 本文表 1 的五个数值由本示例定义；图 1 由同一组数值生成；平均值和相对偏差按式（1）与式（2）计算。",
        3, [32])
    add("appendix-heading", "heading", "附录 A　交叉引用与稳定标识", 3, [33], level=1)
    add("appendix", "paragraph", [
        *runs("附录仍属于本次处理范围，不应遗漏。核对入口："),
        {"t": "xref", "target": "table-1", "label": "表 1"}, *runs("、"),
        {"t": "xref", "target": "figure-1", "label": "图 1"}, *runs("、"),
        {"t": "xref", "target": "equation-2", "label": "式（2）"},
        *runs("。链接应定位对应对象，标识不得因字号或主题切换而变化。"),
    ], 3, [34, 35])
    article = {
        "format": "gareader.article", "version": "1.0", "document_key": "scan-zh-20261020",
        "mode": "zh_original", "source_language": "zh-CN",
        "title": {"source": "中文运行记录的结构化阅读示例", "zh": None},
        "authors": [], "year": 2026, "doi": None, "is_demo": True,
        "scope": {"kind": "full", "description": "扫描原文件三页全文，包括两公式、两表、一图、脚注、参考和附录；不包含重复页眉页脚。"},
        "suggested_tags": ["结构化阅读"],
        "sources": [{"id": "scan", "path": "sources/original.pdf", "role": "primary", "language": "zh-CN",
                     "media_type": "application/pdf", "sha256": digest(SOURCE),
                     "page_count": 3, "derived_from": None}],
        "units": units,
    }
    report = {
        "format": "gareader.quality", "version": "1.0", "document_key": article["document_key"],
        "production": {"method": "Windows.Media.Ocr 简体中文逐页识别；Codex 对照扫描页面图像纠正识别、表格阅读顺序和数学符号；原图像素提取，未重绘。未读取黄金 article.json 或 DOCX。",
                       "ocr_status": "performed", "translation_status": "not_required",
                       "human_review": "not_performed", "review_record": None},
        "coverage": {"scope": "full", "source_pages": 3, "status": "checked",
                     "excluded": [{"locator": "各页重复页眉及页脚页码", "reason": "不属于正文内容；原文件保留"}]},
        "checks": [{"name": "数字、单位和上下标", "status": "pass",
                    "detail": "从扫描图片核对负荷 100/80/60/80/100%、时刻 0–4 h、平均值 84%、相对偏差 −40%；求和上限 N、下限 i=1 及 pᵢ、eᵢ、p_ref。"},
                   {"name": "对象与顺序", "status": "pass",
                    "detail": "三页按视觉顺序恢复；2 表、2 公式、1 图、3 列表项、脚注、2 参考条目和附录。"},
                   {"name": "人工学术复核", "status": "not_run", "detail": "只有自动计算与 Codex 图像核对，不冒称人工审核。"}],
        "issues": [],
    }
    for name, value in [("article.json", article), ("quality/report.json", report)]:
        (folder / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    spec = importlib.util.spec_from_file_location("scan_build_kit", ROOT / "app/library/production_kit/tools/gareader_toolkit.py")
    kit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(kit)
    print(json.dumps(kit.build(folder), ensure_ascii=False))
    print(json.dumps(kit.pack(folder, WORK / "scan-result.gareader.zip"), ensure_ascii=False))
    assert sum([100, 80, 60, 80, 100]) / 5 == 84
    assert (60 - 100) / 100 * 100 == -40
    audit = {
        "time": datetime.now(timezone.utc).isoformat(),
        "source_sha256": digest(SOURCE), "ocr_sha256": digest(WORK / "raw-ocr.json"),
        "article_sha256": digest(folder / "article.json"),
        "result_sha256": digest(WORK / "scan-result.gareader.zip"),
        "counts": dict(Counter(u["kind"] for u in units)),
        "input_files_read": ["tests/ocr_input_scan.pdf", "page-1.png", "page-2.png", "page-3.png", "raw-ocr.json"],
        "golden_answer_read_during_production": False,
        "reviewer_type": "AI visual verification plus arithmetic, no human review",
        "corrections": ["中文字符空格合并、漏字和标点纠正",
                        "表 1/2 按图中行列重新排序，不采用 OCR 按列输出顺序",
                        "公式 1 的平均值横线、求和号、上限 N 和下限 i=1",
                        "公式 2 的负号、pᵢ/eᵢ/p_ref 及 −40%",
                        "参考条目 1 的 OCR 分行乱序按原图恢复"],
        "units": corrections,
    }
    (WORK / "production-audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
