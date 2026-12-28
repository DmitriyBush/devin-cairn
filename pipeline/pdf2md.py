"""Stage 1: PDF -> MD draft (fitz, per-page markers).

Использование: python pdf2md.py <src_dir> <out_dir>
Инкрементально: перезаписывает только fitz_<stem>.md для PDF каталога.
"""
import fitz
import glob
import os
import sys

DATE = "2026-11-28"
FITZ_VER = fitz.version


def convert(pdf_path, out_dir):
    name = os.path.basename(pdf_path)
    stem = name.rsplit(".pdf", 1)[0]
    doc = fitz.open(pdf_path)
    parts = [
        f"# {stem}\n\n"
        f"Источник: {pdf_path} | страниц: {doc.page_count} | "
        f"извлечено: {DATE} PyMuPDF {FITZ_VER[0]}\n"
    ]
    for i, page in enumerate(doc, 1):
        parts.append(f"\n<!-- стр. {i} -->\n\n" + page.get_text())
    doc.close()
    out_path = os.path.join(out_dir, stem + ".md")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("".join(parts))
    return stem, doc.page_count if False else len(parts) - 1


def main():
    src, out = sys.argv[1], sys.argv[2]
    os.makedirs(out, exist_ok=True)
    for pdf in sorted(glob.glob(os.path.join(src, "*.pdf"))):
        try:
            stem, npages = convert(pdf, out)
            print(f"ok {stem} ({npages} стр)")
        except Exception as e:
            print(f"ERR {os.path.basename(pdf)}: {e}")


if __name__ == "__main__":
    main()
