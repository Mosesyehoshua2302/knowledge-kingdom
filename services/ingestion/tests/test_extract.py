"""Task 1: extraction with size and type checks (Req 1, 6)."""
import base64

import pytest

from fixtures.builders import make_docx, make_pdf, read, resume_lines
from ingestion.common import MAX_BYTES, IngestionError, decode_file
from ingestion.extract import extract_text


def test_plain_text():
    text = extract_text("resume.txt", read("resume_basic.txt").encode())
    assert text.startswith("Jordan Rivera")
    assert "Acme Payments" in text


def test_pdf():
    text = extract_text("resume.PDF", make_pdf(resume_lines()))
    assert "Senior Software Engineer, Acme Payments" in text
    assert "Experience" in text


def test_docx_list_items_get_bullets():
    text = extract_text("resume.docx", make_docx(resume_lines()))
    assert "Experience" in text
    assert "- Mentored four engineers through promotion." in text


def test_utf8_bom_is_removed():
    assert extract_text("a.txt", "\ufeffSkills\nGo".encode("utf-8")) == "Skills\nGo"


@pytest.mark.parametrize(
    "name,data,status,reason",
    [
        ("resume.png", b"\x89PNG", 415, "unsupported"),
        ("resume", b"text", 415, "unsupported"),
        ("resume.doc", b"text", 415, "unsupported"),
        ("resume.txt", b"", 422, "empty"),
        ("resume.txt", b"   \n\n  ", 422, "no readable text"),
        ("resume.txt", b"\xff\xfe\x00b\x00a", 422, "plain text"),
        ("resume.txt", b"\xc3\x28 bad utf8", 422, "UTF-8"),
        ("resume.pdf", b"not a pdf at all", 422, "PDF"),
        ("resume.pdf", b"%PDF-1.4 truncated garbage", 422, "PDF"),
        ("resume.docx", b"PK not really a zip", 422, "DOCX"),
    ],
)
def test_rejects_bad_files(name, data, status, reason):
    with pytest.raises(IngestionError) as err:
        extract_text(name, data)
    assert err.value.status == status
    assert reason in err.value.reason


def test_pdf_without_text_layer_is_unreadable():
    with pytest.raises(IngestionError) as err:
        extract_text("scan.pdf", make_pdf(None))
    assert err.value.status == 422


def test_size_limit():
    extract_text("big.txt", b"a" * MAX_BYTES)
    with pytest.raises(IngestionError) as err:
        extract_text("big.txt", b"a" * (MAX_BYTES + 1))
    assert err.value.status == 413


def test_decode_file_size_limit():
    ok = base64.b64encode(b"a" * MAX_BYTES).decode()
    assert len(decode_file({"filename": "a.txt", "content_base64": ok})[1]) == MAX_BYTES
    big = base64.b64encode(b"a" * (MAX_BYTES + 1)).decode()
    with pytest.raises(IngestionError) as err:
        decode_file({"filename": "a.txt", "content_base64": big})
    assert err.value.status == 413


def test_decode_file_rejects_bad_base64_and_cleans_name():
    with pytest.raises(IngestionError) as err:
        decode_file({"filename": "a.txt", "content_base64": "@@@"})
    assert err.value.status == 400
    name, _ = decode_file({"filename": "../../etc/My CV.txt", "content_base64": "YQ=="})
    assert name == "My_CV.txt"
