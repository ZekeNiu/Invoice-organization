from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path


def image_paths(source: Path) -> list[Path]:
    if source.suffix.lower() != ".pdf":
        return [source]

    import fitz  # PyMuPDF

    out: list[Path] = []
    tmp = Path(tempfile.mkdtemp(prefix="invoice_ocr_pdf_"))
    doc = fitz.open(source)
    for index, page in enumerate(doc):
        pix = page.get_pixmap(dpi=220)
        target = tmp / f"page_{index + 1:03d}.png"
        pix.save(target)
        out.append(target)
    return out


def run_ocr(source: Path) -> str:
    from paddleocr import PaddleOCR

    ocr = PaddleOCR(use_angle_cls=True, lang="ch")
    parts: list[str] = []
    for image in image_paths(source):
        result = ocr.ocr(str(image), cls=True)
        for page in result or []:
            for line in page or []:
                try:
                    parts.append(str(line[1][0]))
                except Exception:
                    continue
    return "\n".join(parts)


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: ocr_worker.py <source> <cache_json>", file=sys.stderr)
        return 2
    source = Path(sys.argv[1])
    cache_json = Path(sys.argv[2])
    text = run_ocr(source)
    cache_json.parent.mkdir(parents=True, exist_ok=True)
    cache_json.write_text(
        json.dumps({"source": str(source), "text": text}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
