#!/usr/bin/env python3
"""
Build a lightweight local knowledge base from finance PDFs.

Input:
  data/books/*.pdf (the two books listed in PDF_FILES)

Output:
  data/knowledge/books.jsonl
  data/knowledge/books_meta.json
"""

import json
import os
import re
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
BOOKS_DIR = PROJECT_ROOT / "data" / "books"
KNOWLEDGE_DIR = PROJECT_ROOT / "data" / "knowledge"
BOOKS_JSONL = KNOWLEDGE_DIR / "books.jsonl"
BOOKS_META = KNOWLEDGE_DIR / "books_meta.json"
TESSDATA_DIR = PROJECT_ROOT / "data" / "tessdata"
OCR_TMP_DIR = PROJECT_ROOT / "data" / "ocr_tmp"

PDF_FILES = [
    BOOKS_DIR / "金融市场技术分析(（美）约翰·墨菲).pdf",
    BOOKS_DIR / "交易心理分析(马克道格拉斯).pdf",
]


def extract_text_with_pdftotext(pdf_path: Path) -> str:
    """Extract text with Poppler's pdftotext."""
    OCR_TMP_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=str(OCR_TMP_DIR)) as tmpdir:
        out_path = Path(tmpdir) / f"{pdf_path.stem}.txt"
        subprocess.run(
            ["pdftotext", "-layout", "-enc", "UTF-8", str(pdf_path), str(out_path)],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        return out_path.read_text(encoding="utf-8", errors="ignore")


def pdf_page_count(pdf_path: Path) -> int:
    result = subprocess.run(
        ["pdfinfo", str(pdf_path)],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    match = re.search(r"^Pages:\s+(\d+)", result.stdout, flags=re.MULTILINE)
    return int(match.group(1)) if match else 0


def has_chinese_tesseract_data() -> bool:
    local = TESSDATA_DIR / "chi_sim.traineddata"
    if local.exists():
        return True
    result = subprocess.run(
        ["tesseract", "--list-langs"],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    return "chi_sim" in result.stdout.split()


def extract_text_with_ocr(pdf_path: Path) -> str:
    """OCR a scanned PDF with pdftoppm + tesseract."""
    if not has_chinese_tesseract_data():
        raise RuntimeError(
            "PDF 是扫描版，但未找到中文 OCR 语言包 chi_sim.traineddata。"
            "请先安装 tesseract 中文语言包，或放到 data/tessdata/。"
        )

    page_count = pdf_page_count(pdf_path)
    if page_count <= 0:
        return ""

    env = None
    lang = "chi_sim+eng"
    if (TESSDATA_DIR / "chi_sim.traineddata").exists():
        env = {**os.environ, "TESSDATA_PREFIX": str(TESSDATA_DIR)}
        lang = "chi_sim"

    pages: list[str] = []
    OCR_TMP_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=str(OCR_TMP_DIR)) as tmpdir:
        tmp = Path(tmpdir)
        for page in range(1, page_count + 1):
            prefix = tmp / f"page_{page:04d}"
            subprocess.run(
                [
                    "pdftoppm",
                    "-r",
                    "150",
                    "-f",
                    str(page),
                    "-l",
                    str(page),
                    "-png",
                    str(pdf_path),
                    str(prefix),
                ],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            matches = sorted(tmp.glob(f"page_{page:04d}-*.png"))
            if not matches:
                raise FileNotFoundError(f"pdftoppm did not create an image for page {page}")
            image_path = matches[0]
            result = subprocess.run(
                ["tesseract", str(image_path), "stdout", "-l", lang, "--psm", "6"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
            )
            if result.returncode != 0:
                raise RuntimeError(
                    f"OCR failed on {pdf_path.name} page {page}: {result.stderr[:500]}"
                )
            pages.append(result.stdout.strip())
            if page % 25 == 0:
                print(f"OCR {pdf_path.name}: {page}/{page_count} pages", flush=True)

    return "\f".join(pages)


def normalize_text(text: str) -> str:
    text = text.replace("\u3000", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def split_pages(text: str) -> list[str]:
    pages = text.split("\f")
    return [normalize_text(page) for page in pages if normalize_text(page)]


def chunk_page(page_text: str, max_chars: int = 900, overlap: int = 120) -> list[str]:
    """Chunk a page into paragraph-aware text blocks."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", page_text) if p.strip()]
    chunks: list[str] = []
    current = ""

    for paragraph in paragraphs:
        paragraph = re.sub(r"\s*\n\s*", " ", paragraph).strip()
        if not paragraph:
            continue

        if len(paragraph) > max_chars:
            if current:
                chunks.append(current.strip())
                current = ""
            start = 0
            while start < len(paragraph):
                chunks.append(paragraph[start:start + max_chars].strip())
                start += max_chars - overlap
            continue

        candidate = f"{current}\n{paragraph}".strip() if current else paragraph
        if len(candidate) <= max_chars:
            current = candidate
        else:
            chunks.append(current.strip())
            tail = current[-overlap:] if overlap and len(current) > overlap else ""
            current = f"{tail}\n{paragraph}".strip() if tail else paragraph

    if current:
        chunks.append(current.strip())

    return [chunk for chunk in chunks if len(chunk) >= 40]


def build() -> dict:
    KNOWLEDGE_DIR.mkdir(parents=True, exist_ok=True)

    records: list[dict] = []
    book_stats = []

    for pdf_path in PDF_FILES:
        if not pdf_path.exists():
            book_stats.append({"file": pdf_path.name, "status": "missing", "chunks": 0})
            continue

        text = extract_text_with_pdftotext(pdf_path)
        if len(normalize_text(text)) < 200:
            text = extract_text_with_ocr(pdf_path)
        pages = split_pages(text)
        chunk_count = 0

        for page_index, page_text in enumerate(pages, start=1):
            for chunk_index, chunk in enumerate(chunk_page(page_text), start=1):
                chunk_count += 1
                records.append({
                    "id": f"{pdf_path.stem}:p{page_index}:c{chunk_index}",
                    "book": pdf_path.stem,
                    "source_file": pdf_path.name,
                    "page": page_index,
                    "chunk": chunk_index,
                    "text": chunk,
                })

        book_stats.append({
            "file": pdf_path.name,
            "status": "ok",
            "pages": len(pages),
            "chunks": chunk_count,
        })

    with BOOKS_JSONL.open("w", encoding="utf-8") as f:
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    meta = {
        "built_at": datetime.now().isoformat(timespec="seconds"),
        "records": len(records),
        "books": book_stats,
        "format": "jsonl",
        "chunking": {"max_chars": 900, "overlap": 120},
    }
    BOOKS_META.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


if __name__ == "__main__":
    result = build()
    print(json.dumps(result, ensure_ascii=False, indent=2))
