"""Real isolated parser rejection checks and a synthetic mixed-page detector check."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
from library.media_sandbox import inspect_media, SandboxError


def mixed_pdf():
    # An inert image plus >40 text characters: a page header must not hide
    # the large image region from OCR-review detection. This is not OCR proof.
    content = (b"BT /F1 12 Tf 40 760 Td "
               b"(A long textual header must not hide a large image region requiring review.) Tj ET\n"
               b"q 500 0 0 650 50 50 cm /Im1 Do Q\n")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Resources << /Font << /F1 4 0 R >> /XObject << /Im1 5 0 R >> >> /Contents 6 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceGray /BitsPerComponent 8 /Length 1 >>\nstream\n\xff\nendstream",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"endstream",
    ]
    raw = b"%PDF-1.4\n"
    offsets = []
    for index, item in enumerate(objects, 1):
        offsets.append(len(raw))
        raw += str(index).encode() + b" 0 obj\n" + item + b"\nendobj\n"
    start = len(raw)
    raw += b"xref\n0 7\n0000000000 65535 f \n"
    raw += b"".join(f"{offset:010} 00000 n \n".encode() for offset in offsets)
    return raw + b"trailer\n<< /Size 7 /Root 1 0 R >>\nstartxref\n" + str(start).encode() + b"\n%%EOF\n"


def main():
    report = {"time": datetime.now(timezone.utc).isoformat(), "checks": []}
    with ZipFile(ROOT / "app/resources/v5/zh_standard.gareader.zip") as archive:
        original = archive.read("sources/original.docx")
    import io
    with ZipFile(io.BytesIO(original)) as archive:
        entries = {name: archive.read(name) for name in archive.namelist()}
    with tempfile.TemporaryDirectory(prefix="negative-media-", dir=ROOT / "test-runs/v5") as temporary:
        folder = Path(temporary)
        bad = []
        for key, added in {
            "macro": {"word/vbaProject.bin": b"inert-test-content"},
            "ole": {"word/embeddings/oleObject1.bin": b"inert-test-content"},
            "external-template": {"word/_rels/settings.xml.rels": b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="x" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/attachedTemplate" TargetMode="External" Target="https://invalid.example/template"/></Relationships>'},
            "unsupported-content": {"word/document.xml": entries["word/document.xml"].replace(b"</w:body>", b'<w:altChunk xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/></w:body>')},
        }.items():
            path = folder / (key + ".docx")
            with ZipFile(path, "w", ZIP_DEFLATED) as archive:
                for name, value in (entries | added).items():
                    archive.writestr(name, value)
            bad.append((key, path))
        fake = folder / "fake.png"
        fake.write_bytes(b"<html>inert type-mismatch fixture</html>")
        bad.append(("spoofed-image", fake))
        for key, path in bad:
            try:
                inspect_media({key: path}, folder / "parser")
            except SandboxError as error:
                kind = getattr(error, "diagnostic", {}).get("type")
                assert kind in {"ValueError", "UnidentifiedImageError"}, "An isolation failure is not a validation pass."
                report["checks"].append({"name": key, "status": "PASS", "rejected": True, "error_type": kind})
                print("PASS native rejection: " + key, flush=True)
            else:
                raise AssertionError("Unexpected acceptance: " + key)
        path = folder / "mixed-page.pdf"
        path.write_bytes(mixed_pdf())
        info = inspect_media({"mixed": path}, folder / "parser")["items"]["mixed"]
        page = info["index"]["pages"][0]
        assert len(page["text"].strip()) > 40 and page["large_image_count"] == 1
        assert info["ocr_review_pages"] == [0]
        report["checks"].append({"name": "text-header-plus-large-image", "status": "PASS",
                                 "text_characters": len(page["text"]), "ocr_review_pages": info["ocr_review_pages"],
                                 "scope": "Synthetic region detector check, not OCR execution."})
        print("PASS mixed-page OCR-review detector", flush=True)
    (ROOT / "evidence/v5/native-negative.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
