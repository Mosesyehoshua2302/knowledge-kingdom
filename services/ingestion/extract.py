"""Text extraction for PDF, DOCX and plain text uploads.

PDF uses pypdf (text layer only, no OCR). DOCX is read with the standard
library, since a .docx is a zip with the text in word/document.xml.
"""
import io
import re
import zipfile
from xml.etree import ElementTree

from .common import ALLOWED_EXTENSIONS, MAX_BYTES, IngestionError

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_MAX_DOCX_XML = 20 * 1024 * 1024  # guards against zip bombs


def file_type(filename: str) -> str:
    lower = filename.lower()
    for ext in ALLOWED_EXTENSIONS:
        if lower.endswith(ext):
            return ext[1:]
    raise IngestionError(415, "unsupported file type, use PDF, DOCX or TXT")


def extract_text(filename: str, data: bytes) -> str:
    """Return the document text, or raise IngestionError (4xx) with a reason."""
    kind = file_type(filename)
    if not data:
        raise IngestionError(422, "file is empty")
    if len(data) > MAX_BYTES:
        raise IngestionError(413, "file is larger than 4 MB")
    if kind == "pdf":
        text = _pdf(data)
    elif kind == "docx":
        text = _docx(data)
    else:
        text = _txt(data)
    text = _clean(text)
    if not text:
        raise IngestionError(422, "no readable text found in the file")
    return text


def _pdf(data: bytes) -> str:
    if not data.lstrip().startswith(b"%PDF"):
        raise IngestionError(422, "file is not a readable PDF")
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise IngestionError(422, "PDF is password protected")
        return "\n".join((page.extract_text() or "") for page in reader.pages)
    except IngestionError:
        raise
    except Exception:
        raise IngestionError(422, "file is not a readable PDF") from None


def _docx(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            info = zf.getinfo("word/document.xml")
            if info.file_size > _MAX_DOCX_XML:
                raise IngestionError(422, "DOCX content is too large to read")
            root = ElementTree.fromstring(zf.read(info))
    except IngestionError:
        raise
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError):
        raise IngestionError(422, "file is not a readable DOCX") from None
    lines = []
    for para in root.iter(f"{_W}p"):
        parts = []
        for node in para.iter():
            if node.tag == f"{_W}t":
                parts.append(node.text or "")
            elif node.tag in (f"{_W}tab",):
                parts.append("\t")
            elif node.tag in (f"{_W}br", f"{_W}cr"):
                parts.append("\n")
        text = "".join(parts)
        # Word list items have a numPr entry; give them a bullet marker.
        if para.find(f"{_W}pPr/{_W}numPr") is not None and text.strip():
            text = "- " + text.strip()
        lines.append(text)
    return "\n".join(lines)


def _txt(data: bytes) -> str:
    if b"\x00" in data[:4096]:
        raise IngestionError(422, "file is not plain text")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise IngestionError(422, "text file must be UTF-8") from None


def _clean(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
