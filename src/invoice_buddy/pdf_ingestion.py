from pathlib import Path
from threading import Lock

import pymupdf

# MuPDF does not support concurrent access from multiple threads.
pdf_lock = Lock()


def extract_text_from_pdf(file_path: str | Path) -> str:
    with pdf_lock, pymupdf.open(file_path) as document:
        if document.needs_pass:
            raise ValueError("Unlock this PDF before importing.")
        pages = []
        length = 0
        for page in document:
            content = (
                page.get_text(sort=True).replace("\x00", "").replace("\f", "").strip()
            )
            length += len(content)
            if length > 250_000:
                raise ValueError("PDF text exceeds the 250,000 character limit.")
            pages.append(content)
    return "\f".join(pages)
