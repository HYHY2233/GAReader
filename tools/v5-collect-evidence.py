"""Copy an explicit allowlist of sanitized v5 evidence, never credentials or data."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs/v5"
OUT.mkdir(exist_ok=True)
EVIDENCE = ROOT / "evidence/v5"
reports = [
    "workflow.json", "extra-flows.json", "migration.json", "persistence.json",
    "full-restore.json", "restored-browser.json", "parser-isolation.json",
    "native-negative.json", "sample-recheck.json", "keyboard.json",
    "formal-preservation.json", "formal-runtime.json",
    "browser/report.json", "regression/report.json", "zoom/report.json",
]
for name in reports:
    value = json.loads((EVIDENCE / name).read_text(encoding="utf-8"))
    # These are local maintenance artifact locations, not necessary for review.
    if name == "workflow.json":
        value.pop("backup", None)
        value.pop("data_dir", None)
    text = json.dumps(value, ensure_ascii=False, indent=2)
    assert not re.search(r'"(?:password|secret_key|session_key|cookie|csrf_token)"\s*:', text, re.I), name
    assert not re.search(r"[A-Z]:\\\\", text, re.I), name
    target = name.replace("/report", "-report")
    (OUT / target).write_text(text + "\n", encoding="utf-8", newline="\n")
for name in ["backend-final.txt", "deploy-check.txt"]:
    content = (EVIDENCE / name).read_text(encoding="utf-8-sig")
    content = re.sub(re.escape(str(ROOT)), "<project>", content, flags=re.I)
    assert not re.search(r"[A-Z]:\\", content, re.I)
    (OUT / name).write_text(content, encoding="utf-8", newline="\n")
audit = json.loads((ROOT / "test-runs/v5/ocr-blind/production-audit.json").read_text(encoding="utf-8"))
raw_ocr = json.loads((ROOT / "test-runs/v5/ocr-blind/raw-ocr.json").read_text(encoding="utf-8"))
audit["ocr_run"] = {key: raw_ocr[key] for key in ["engine", "language", "timestamp", "input_contract"]}
audit["ocr_run"]["pages"] = [{
    "page_index": p["page_index"], "width": p["width"], "height": p["height"],
    "recognized_lines": len(p["lines"]), "image_sha256": p["image_sha256"],
} for p in raw_ocr["pages"]]
(OUT / "ocr-audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
for name in [
    "browser/upload-1366.png", "browser/chinese-390-light.png",
    "browser/chinese-1366-light.png", "browser/mixed-1366-both.png",
    "browser/mixed-1366-zh.png", "regression/active-390.png",
    "regression/rtl-source.png", "zoom/native-200-40.png", "zoom/native-200-19.png",
]:
    source = EVIDENCE / name
    if not source.is_file():
        raise RuntimeError("Missing actual screenshot: " + name)
    shutil.copyfile(source, OUT / source.name)
commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
manifest = {
    "collected_at": datetime.now(timezone.utc).isoformat(),
    "code_commit": commit,
    "base_commit": "a7b2adaf0756d41e29e7775f2a26559134013536",
    "formal_build": json.loads((OUT / "formal-runtime.json").read_text())["build"],
    "environment": {"os": platform.platform(), "python": sys.version.split()[0],
                    "node": subprocess.check_output(["node", "--version"], text=True).strip()},
    "evidence_scope": "Real isolated runs on 2026-10-20; earlier workflow/regression runs occurred during implementation. Final backend, native specimens, main browser, keyboard and formal upgrade cover the final source. Browser DOM mocks are reported separately.",
    "not_included": ["passwords", "keys", "database rows", "sessions", "backups", "staging", "failed-run screenshots"],
    "files": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
              for p in sorted(OUT.iterdir()) if p.is_file() and p.name != "run-manifest.json"},
}
(OUT / "run-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
print(f"Collected {len(manifest['files'])} reviewed evidence files for {commit[:12]}.")
