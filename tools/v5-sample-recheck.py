"""Recheck completed specimens against the final native validator, without publishing."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
from library.result_packages import PackageError, unpack_result, validate_result

report = {"time": datetime.now(timezone.utc).isoformat(), "checks": []}
samples = {
    "standard": ROOT / "app/resources/v5/zh_standard.gareader.zip",
    "scan": ROOT / "test-runs/v5/ocr-blind/scan-result.gareader.zip",
    "docx": ROOT / "test-runs/v5/extra-01/docx-result.gareader.zip",
    "translated": ROOT / "test-runs/v5/extra-01/translated.gareader.zip",
    "rtl": ROOT / "test-runs/v5/extra-01/rtl-result.gareader.zip",
    "missing-equation": ROOT / "test-runs/v5/extra-01/docx-missing-equation.gareader.zip",
}
for name, source in samples.items():
    with tempfile.TemporaryDirectory(prefix="recheck-", dir=ROOT / "test-runs/v5") as temporary:
        folder = Path(temporary) / "result"
        names = unpack_result(source, folder)
        try:
            validate_result(folder, names, Path(temporary) / "parser")
        except PackageError as error:
            assert name == "missing-equation" and error.issue["code"] == "SOURCE_OBJECT_MISSING", error
            report["checks"].append({"name": name, "status": "PASS", "blocked": error.issue["code"]})
        else:
            assert name != "missing-equation"
            report["checks"].append({"name": name, "status": "PASS"})
        print("PASS final native validation: " + name, flush=True)
(ROOT / "evidence/v5/sample-recheck.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
