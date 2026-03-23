"""File discovery, preparation, and page storage — all via PDF."""
import hashlib
import re
import sqlite3
from pathlib import Path

from pulp.config import get_root, get_converted_dir, get_images_dir
from pulp.converter import is_supported_format, convert_to_pdf, get_page_count, extract_pdf_pages
from pulp.db import insert_document, find_document_by_hash, insert_page, insert_embedding
from pulp.embedder import embed_text

MAX_INGEST_PAGES = 1000


def store_page(
    conn: sqlite3.Connection,
    doc_id: int,
    page_num: int,
    content: str,
    summary: str | None,
    content_type: str | None = None,
    image_path: str | None = None,
) -> int:
    """Store a page and its embedding. Returns page_id."""
    if content_type is None:
        content_type = detect_content_type(content)
    token_count = estimate_token_count(content)
    quality = compute_quality_score(content)

    page_id = insert_page(
        conn, doc_id, page_num, content, summary,
        content_type, token_count,
        quality_score=quality, image_path=image_path,
    )

    embedding = embed_text(content)
    insert_embedding(conn, page_id, embedding)

    return page_id


def detect_content_type(content: str) -> str:
    has_table = bool(re.search(r"\|.+\|", content))
    has_figure = bool(re.search(r"(?i)\bfigure\s+\d", content))

    if has_table and has_figure:
        return "mixed"
    if has_table:
        return "table"
    if has_figure:
        return "figure"
    return "text"


def estimate_token_count(content: str) -> int:
    return len(content) // 3


def compute_quality_score(content: str) -> float:
    text = content.strip()
    if not text:
        return 0.0

    length = len(text)
    length_score = min(1.0, max(0.0, (length - 20) / 180))

    readable = sum(
        1 for c in text
        if c.isalnum() or c in ' \t\n\u3002\u3001\uff0e\uff0c\u30fb\uff1a\uff1b\uff01\uff1f\u300c\u300d\u300e\u300f\uff08\uff09()[]{}+-=/<>%&#@'
        or '\u3000' <= c <= '\u9fff' or '\uff00' <= c <= '\uffef'
    )
    readable_ratio = readable / length

    unique_ratio = min(1.0, len(set(text)) / min(length, 200))

    return round(length_score * 0.3 + readable_ratio * 0.5 + unique_ratio * 0.2, 3)


def is_readable_text(content: str) -> bool:
    return compute_quality_score(content) > 0.3


def scan_files(path: str | Path) -> list[Path]:
    root = get_root()
    target = root / Path(path)
    if not target.exists():
        return []
    if target.is_file():
        return [target] if is_supported_format(target) else []
    files = []
    for p in sorted(target.rglob("*")):
        if p.is_file() and is_supported_format(p):
            files.append(p)
    return files


def compute_file_hash(filepath: str | Path) -> str:
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def _get_pdf_for_source(source_path: Path) -> Path | None:
    """Get the PDF for a source file. Returns the source itself if PDF, or the converted PDF."""
    if source_path.suffix.lower() == ".pdf":
        return source_path

    converted_dir = get_converted_dir()
    pdf_path = converted_dir / f"{source_path.stem}.pdf"
    if pdf_path.exists():
        return pdf_path

    try:
        return convert_to_pdf(source_path, converted_dir)
    except RuntimeError:
        return None


def prepare_files(conn: sqlite3.Connection, path: str) -> dict:
    """Discover, convert, and register files."""
    root = get_root()
    files_out = []
    skipped = []

    candidates = scan_files(path)

    for fpath in candidates:
        rel = fpath.relative_to(root)

        file_hash = compute_file_hash(fpath)
        existing = find_document_by_hash(conn, file_hash)
        if existing is not None:
            skipped.append({"file": str(rel), "reason": "Already ingested"})
            continue

        fmt = fpath.suffix.lower().lstrip(".")

        # Convert to PDF (or use source if already PDF)
        pdf_path = _get_pdf_for_source(fpath)
        if pdf_path is None:
            skipped.append({"file": str(rel), "reason": "PDF conversion failed"})
            continue

        try:
            total_pages = get_page_count(pdf_path)
        except Exception:
            total_pages = 0

        file_size = fpath.stat().st_size
        doc_id = insert_document(
            conn,
            filename=fpath.name,
            filepath=str(rel),
            format=fmt,
            file_hash=file_hash,
            page_count=total_pages,
            file_size_bytes=file_size,
        )

        files_out.append({
            "doc_id": doc_id,
            "original": str(rel),
            "total_pages": total_pages,
            "format": fmt,
            "status": "ready",
        })

    return {"files": files_out, "skipped": skipped}


def _generate_page_images(pdf_path: Path, doc_id: int, on_progress=None) -> dict[int, str]:
    """Generate page images from PDF. Returns {page_num: image_path}."""
    from pulp.converter import render_page_images

    root = get_root()
    images_dir = get_images_dir()

    if on_progress:
        on_progress("images", 0, 0)

    try:
        paths = render_page_images(pdf_path, images_dir, doc_id)
    except Exception:
        return {}

    if on_progress:
        on_progress("images_done", len(paths), len(paths))

    result = {}
    for i, p in enumerate(paths, 1):
        try:
            result[i] = str(p.relative_to(root))
        except ValueError:
            result[i] = str(p)
    return result


def ingest_document(
    conn: sqlite3.Connection,
    doc_id: int,
    source_path: str | Path,
    on_progress=None,
    generate_images: bool = True,
) -> int:
    """Extract text from all PDF pages and store with embeddings.

    All formats go through PDF — page_num always matches PDF page number.
    """
    source_path = Path(source_path)

    if on_progress:
        on_progress("extract", 0, 0)

    # Get PDF (convert if needed)
    pdf_path = _get_pdf_for_source(source_path)
    if pdf_path is None:
        return 0

    # Extract text from PDF pages
    pages = extract_pdf_pages(pdf_path)
    total = len(pages)
    count = 0

    # Generate page images from PDF
    image_map = _generate_page_images(pdf_path, doc_id, on_progress=on_progress) if generate_images else {}

    for i, text in enumerate(pages, 1):
        if not text.strip():
            continue
        if not is_readable_text(text):
            continue
        img_path = image_map.get(i)
        store_page(conn, doc_id=doc_id, page_num=i, content=text, summary=None, image_path=img_path)
        count += 1
        if on_progress:
            on_progress("embed", i, total)

    return count


def ingest_all(conn: sqlite3.Connection, path: str, on_progress=None, generate_images: bool = True) -> dict:
    """Prepare and ingest all files under path."""
    root = get_root()
    result = prepare_files(conn, path)

    ingested = []
    total_files = len(result["files"])
    for file_idx, f in enumerate(result["files"], 1):
        if f["total_pages"] > MAX_INGEST_PAGES:
            result["skipped"].append({
                "file": f["original"],
                "reason": f"Too many pages: {f['total_pages']} (max {MAX_INGEST_PAGES})",
            })
            continue
        doc_id = f["doc_id"]
        source = root / f["original"]
        if on_progress:
            on_progress("file", f["original"], total_files, file_idx)
        count = ingest_document(conn, doc_id, source, on_progress=on_progress, generate_images=generate_images)
        ingested.append({
            "doc_id": doc_id,
            "original": f["original"],
            "pages_ingested": count,
            "total_pages": f["total_pages"],
        })

    # Ingest previously prepared but not yet stored documents
    rows = conn.execute(
        """SELECT d.id, d.filepath, d.format, d.page_count
           FROM documents d
           WHERE NOT EXISTS (SELECT 1 FROM pages p WHERE p.doc_id = d.id)"""
    ).fetchall()

    for row in rows:
        doc_id = row[0]
        filepath = row[1]
        page_count = row[3] or 0
        if any(item["doc_id"] == doc_id for item in ingested):
            continue
        if page_count > MAX_INGEST_PAGES:
            result["skipped"].append({
                "file": filepath,
                "reason": f"Too many pages: {page_count} (max {MAX_INGEST_PAGES})",
            })
            continue

        source = root / filepath
        if not source.exists():
            continue

        total_files += 1
        file_idx = total_files
        if on_progress:
            on_progress("file", filepath, total_files, file_idx)
        count = ingest_document(conn, doc_id, source, on_progress=on_progress, generate_images=generate_images)
        ingested.append({
            "doc_id": doc_id,
            "original": filepath,
            "pages_ingested": count,
            "total_pages": row[3] or 0,
        })

    return {"ingested": ingested, "skipped": result["skipped"]}
