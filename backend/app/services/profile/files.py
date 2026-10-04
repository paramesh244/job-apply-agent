"""Uploaded resume handling: type sniffing and conversion to LLM input parts."""

from __future__ import annotations

import io
import zipfile

from app.llm.provider import ContentPart, DocumentPart, TextPart

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
TXT = "text/plain"


class UnsupportedFile(ValueError):
    pass


def sniff_type(filename: str, data: bytes) -> str:
    """Determine type from magic bytes (never trust the client's content-type)."""
    name = filename.lower()
    if data[:5] == b"%PDF-":
        return PDF
    if data[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if "word/document.xml" in z.namelist():
                    return DOCX
        except zipfile.BadZipFile:
            pass
        raise UnsupportedFile("zip file is not a .docx document")
    if name.endswith((".txt", ".md")):
        try:
            data.decode("utf-8")
            return TXT
        except UnicodeDecodeError as e:
            raise UnsupportedFile("text file is not UTF-8") from e
    raise UnsupportedFile("unsupported file type; upload a PDF, DOCX or TXT resume")


def docx_text(data: bytes) -> str:
    import docx

    d = docx.Document(io.BytesIO(data))
    lines = [p.text for p in d.paragraphs]
    for table in d.tables:
        for row in table.rows:
            lines.append(" | ".join(cell.text.strip() for cell in row.cells))
    return "\n".join(line for line in lines if line.strip())


def pdf_text(data: bytes) -> tuple[str, list[str]]:
    """Text of every page, plus the targets of clickable links (a "LinkedIn" label usually hides
    the actual profile URL)."""
    import logging

    from pypdf import PdfReader

    logging.getLogger("pypdf").setLevel(logging.ERROR)  # noisy about harmless xref quirks
    try:
        reader = PdfReader(io.BytesIO(data))
        pages = list(reader.pages)
    except Exception as e:
        raise UnsupportedFile("could not read this PDF") from e
    text, links = [], []
    for page in pages:
        try:
            text.append(page.extract_text() or "")
        except Exception:  # noqa: S112 - one unreadable page shouldn't sink the rest
            continue
        annots = page.get("/Annots")
        for annot in annots.get_object() if annots is not None else []:
            try:
                action = annot.get_object().get("/A")
                uri = action.get_object().get("/URI") if action is not None else None
                uri = uri.get_object() if uri is not None else None
            except Exception:  # noqa: S112
                continue
            if isinstance(uri, str) and uri.strip():
                links.append(uri.strip())
    return "\n".join(text), links


def docx_links(data: bytes) -> list[str]:
    import docx

    rels = docx.Document(io.BytesIO(data)).part.rels.values()
    return [r.target_ref for r in rels if r.reltype.endswith("/hyperlink") and r.is_external]


def extract_text(content_type: str, data: bytes) -> tuple[str, list[str]]:
    """Plain text and link targets, for the offline reader."""
    if content_type == PDF:
        text, links = pdf_text(data)
    elif content_type == DOCX:
        text, links = docx_text(data), docx_links(data)
    else:
        text, links = data.decode("utf-8"), []
    if len(text.strip()) < 50:
        raise UnsupportedFile(
            "couldn't find any text in this file. If it's a scanned PDF, upload a DOCX or a PDF exported "
            "from your editor"
        )
    return text, links


def to_parts(content_type: str, data: bytes) -> list[ContentPart]:
    if content_type == PDF:
        return [DocumentPart(data=data, media_type=PDF)]
    if content_type == DOCX:
        text = docx_text(data)
    else:
        text = data.decode("utf-8")
    if len(text.strip()) < 50:
        raise UnsupportedFile("could not extract enough text from the resume")
    return [TextPart(f"<resume>\n{text}\n</resume>")]


EXTENSIONS = {PDF: "pdf", DOCX: "docx", TXT: "txt"}
