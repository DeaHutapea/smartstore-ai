"""Skrip terpisah untuk menguji OCR bahasa Indonesia pada 3 PDF scan Tokopedia."""

from pathlib import Path
import io
import os
import shutil
import fitz  # PyMuPDF
import pytesseract
from PIL import Image

CANDIDATE_PATHS = [
    Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
    Path.home() / r"AppData\Local\Programs\Tesseract-OCR\tesseract.exe",
]
for p in CANDIDATE_PATHS:
    if p.exists():
        pytesseract.pytesseract.tesseract_cmd = str(p)
        break
else:
    found = shutil.which("tesseract")
    if found:
        pytesseract.pytesseract.tesseract_cmd = found

TESSDATA_DIR = Path.home() / ".tessdata"
if (TESSDATA_DIR / "ind.traineddata").exists():
    os.environ["TESSDATA_PREFIX"] = str(TESSDATA_DIR)

TARGET_PDFS = [
    "tokopedia jaminan berbelanja.pdf",
    "tokopedia terms.pdf",
    "tokopedia tiki.pdf",
]

KEYWORDS = ["pengembalian barang", "retur", "barang rusak", "tukar barang", "pusat resolusi"]


def ocr_pdf(pdf_path: Path, out_txt: Path, max_pages: int | None = 15) -> str:
    doc = fitz.open(pdf_path)
    total_pages = len(doc) if max_pages is None else min(len(doc), max_pages)
    pages_text: list[str] = []

    for idx in range(total_pages):
        page = doc[idx]
        pix = page.get_pixmap(dpi=200)
        img = Image.open(io.BytesIO(pix.tobytes("png")))
        text = pytesseract.image_to_string(img, lang="ind")
        pages_text.append(f"--- HALAMAN {idx + 1} ---\n{text.strip()}")

    full_text = "\n\n".join(pages_text)
    out_txt.write_text(full_text, encoding="utf-8")
    return full_text


def main() -> None:
    src_dir = Path("data/corpus/marketplace")
    out_dir = Path("data/processed/ocr_preview")
    out_dir.mkdir(parents=True, exist_ok=True)

    for pdf_name in TARGET_PDFS:
        pdf_path = src_dir / pdf_name
        if not pdf_path.exists():
            print(f"[SKIP] File tidak ditemukan: {pdf_path}")
            continue

        out_txt = out_dir / f"{pdf_path.stem}.txt"
        print(f"Memproses OCR: {pdf_name} ...")
        text = ocr_pdf(pdf_path, out_txt, max_pages=15)
        words = text.split()
        lower_text = text.lower()
        hits = {kw: lower_text.count(kw) for kw in KEYWORDS if lower_text.count(kw) > 0}
        print(f"  -> Tersimpan ke {out_txt} ({len(words)} kata) | Kata kunci retur: {hits}")


if __name__ == "__main__":
    main()