"""Document conversion and text extraction — all via PDF."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".pptx", ".xlsx"}

_SOFFICE_CANDIDATES = [
    "soffice",
    r"C:\Program Files\LibreOffice\program\soffice.exe",
    r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
]


def _find_soffice() -> str:
    for candidate in _SOFFICE_CANDIDATES:
        if shutil.which(candidate) or Path(candidate).is_file():
            return candidate
    raise RuntimeError(
        "LibreOffice not found. Install it or add soffice to PATH."
    )


def is_supported_format(filepath: str | Path) -> bool:
    return Path(filepath).suffix.lower() in SUPPORTED_EXTENSIONS


def convert_to_pdf(input_path: str | Path, output_dir: str | Path) -> Path:
    """Convert a document to PDF using LibreOffice headless mode."""
    input_path = Path(input_path)
    output_dir = Path(output_dir)

    soffice = _find_soffice()
    result = subprocess.run(
        [
            soffice,
            "--headless",
            "--convert-to",
            "pdf",
            "--outdir",
            str(output_dir),
            str(input_path),
        ],
        capture_output=True,
        text=True,
    )

    if result.returncode != 0:
        raise RuntimeError(
            f"LibreOffice conversion failed (rc={result.returncode}): {result.stderr}"
        )

    pdf_path = output_dir / f"{input_path.stem}.pdf"
    if not pdf_path.exists():
        raise RuntimeError(
            f"Conversion appeared to succeed but PDF not found at {pdf_path}"
        )

    return pdf_path


def get_page_count(pdf_path: str | Path) -> int:
    import fitz
    doc = fitz.open(str(pdf_path))
    count = len(doc)
    doc.close()
    return count


def extract_pdf_pages(filepath: str | Path) -> list[str]:
    """Extract text per page from a PDF using pdfminer."""
    import io
    from pdfminer.pdfpage import PDFPage
    from pdfminer.pdfinterp import PDFResourceManager, PDFPageInterpreter
    from pdfminer.converter import TextConverter
    from pdfminer.layout import LAParams

    pages = []
    rsrcmgr = PDFResourceManager()
    laparams = LAParams()
    with open(filepath, "rb") as f:
        for page in PDFPage.get_pages(f):
            output = io.StringIO()
            device = TextConverter(rsrcmgr, output, laparams=laparams)
            interpreter = PDFPageInterpreter(rsrcmgr, device)
            interpreter.process_page(page)
            pages.append(output.getvalue())
            device.close()
            output.close()
    return pages


def render_page_images(
    pdf_path: str | Path, output_dir: str | Path, doc_id: int
) -> list[Path]:
    """Render each page of a PDF as a PNG thumbnail (width ~600px)."""
    import fitz

    pdf_path = Path(pdf_path)
    output_dir = Path(output_dir) / str(doc_id)
    output_dir.mkdir(parents=True, exist_ok=True)

    fitz.TOOLS.mupdf_display_errors(False)
    fitz.TOOLS.mupdf_display_warnings(False)
    try:
        doc = fitz.open(pdf_path)
        paths = []
        for page_num in range(len(doc)):
            page = doc[page_num]
            zoom = 600.0 / page.rect.width if page.rect.width > 0 else 1.0
            mat = fitz.Matrix(zoom, zoom)
            pix = page.get_pixmap(matrix=mat)
            out_path = output_dir / f"{page_num + 1}.png"
            pix.save(str(out_path))
            paths.append(out_path)
        doc.close()
    finally:
        fitz.TOOLS.mupdf_display_errors(True)
        fitz.TOOLS.mupdf_display_warnings(True)
    return paths


def create_highlighted_pdf(
    pdf_path: str | Path,
    terms: list[str],
    hit_pages: list[int] | None,
    output_path: str | Path,
) -> Path:
    """Create a copy of a PDF with query terms highlighted in yellow."""
    import fitz

    pdf_path = Path(pdf_path)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    fitz.TOOLS.mupdf_display_errors(False)
    fitz.TOOLS.mupdf_display_warnings(False)
    try:
        doc = fitz.open(pdf_path)
        if hit_pages:
            valid = [p - 1 for p in hit_pages if 0 < p <= len(doc)]
            pages_to_search = valid if valid else range(len(doc))
        else:
            pages_to_search = range(len(doc))
        for page_idx in pages_to_search:
            page = doc[page_idx]
            for term in terms:
                rects = page.search_for(term)
                for rect in rects:
                    annot = page.add_highlight_annot(rect)
                    annot.update()
        doc.save(str(output_path))
        doc.close()
    finally:
        fitz.TOOLS.mupdf_display_errors(True)
        fitz.TOOLS.mupdf_display_warnings(True)

    return output_path
