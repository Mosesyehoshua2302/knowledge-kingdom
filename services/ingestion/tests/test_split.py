"""Task 2.2: chunk ids and metadata (Req 3)."""
from fixtures.builders import make_docx, make_pdf, read, resume_lines
from ingestion.extract import extract_text
from ingestion.split import read_jd_header, split_jd, split_resume


def by_id(chunks):
    return {c.chunk_id: c for c in chunks}


def test_resume_roles_and_bullets():
    chunks = by_id(split_resume("user-a", 3, read("resume_basic.txt")))
    assert chunks["resume:v3:experience:0"].text == "Senior Software Engineer, Acme Payments | 2021 - Present"
    assert chunks["resume:v3:experience:0:bullet:1"].text.endswith(
        "handling 2,000 requests per second with p99 latency under 80 ms."
    )
    assert "resume:v3:experience:0:bullet:2" in chunks
    assert "resume:v3:experience:0:bullet:3" not in chunks
    assert chunks["resume:v3:experience:1"].text.startswith("Software Engineer, DataCo")
    assert "resume:v3:experience:1:bullet:1" in chunks
    assert "Token bucket" in chunks["resume:v3:projects:0:bullet:0"].text
    assert chunks["resume:v3:skills:0"].text.startswith("Python, Go")
    assert chunks["resume:v3:education:0"].text.startswith("B.S.")
    assert chunks["resume:v3:summary:0"].text.startswith("Backend engineer")


def test_bullet_chunk_carries_its_role():
    chunks = by_id(split_resume("user-a", 1, read("resume_basic.txt")))
    assert chunks["resume:v1:experience:1:bullet:0"].text.startswith("Software Engineer, DataCo")


def test_contact_header_is_not_indexed():
    texts = " ".join(c.text for c in split_resume("user-a", 1, read("resume_basic.txt")))
    assert "jordan.rivera@example.com" not in texts


def test_resume_metadata():
    for c in split_resume("user-a", 2, read("resume_basic.txt")):
        assert c.metadata == {"user_id": "user-a", "source_type": "resume", "version": 2, "chunk_id": c.chunk_id}


def test_ids_are_stable():
    text = read("resume_basic.txt")
    first = [(c.chunk_id, c.text) for c in split_resume("user-a", 1, text)]
    again = [(c.chunk_id, c.text) for c in split_resume("user-a", 1, text)]
    assert first == again
    assert len({cid for cid, _ in first}) == len(first)


def test_pdf_and_docx_give_the_same_ids_as_text():
    want = {c.chunk_id for c in split_resume("u", 1, read("resume_basic.txt"))}
    for name, data in (("r.pdf", make_pdf(resume_lines())), ("r.docx", make_docx(resume_lines()))):
        got = {c.chunk_id for c in split_resume("u", 1, extract_text(name, data))}
        assert got == want, name


def test_resume_without_headings_falls_back_to_general_section():
    chunks = split_resume("u", 1, read("resume_no_headings.txt"))
    assert [c.chunk_id for c in chunks] == ["resume:v1:general:0"]
    assert chunks[0].metadata == {"user_id": "u", "source_type": "resume", "version": 1, "chunk_id": "resume:v1:general:0"}


def test_general_fallback_splits_paragraphs_and_bullets():
    text = "Sam Lee\nBackend engineer.\n\nBuilt a billing system.\n- Cut costs 20%\n- Led a team of 4\n"
    chunks = split_resume("u", 2, text)
    assert [(c.chunk_id, c.text) for c in chunks] == [
        ("resume:v2:general:0", "Sam Lee Backend engineer."),
        ("resume:v2:general:1", "Built a billing system."),
        ("resume:v2:general:2", "Cut costs 20%"),
        ("resume:v2:general:3", "Led a team of 4"),
    ]
    assert [c.chunk_id for c in split_resume("u", 2, text)] == [c.chunk_id for c in chunks]


def test_blank_resume_gives_no_chunks():
    assert split_resume("u", 1, "") == []


def test_jd_sections():
    chunks = by_id(split_jd("user-a", "sess-42", 1, read("jd_backend.txt")))
    assert chunks["jd:sess-42:requirements:0"].text.startswith("5+ years")
    assert chunks["jd:sess-42:requirements:2"].text.startswith("Strong grasp")
    # "Nice to have" continues the requirements numbering.
    assert chunks["jd:sess-42:requirements:3"].text.startswith("Healthcare")
    assert chunks["jd:sess-42:responsibilities:1"].text.startswith("Run services")
    assert chunks["jd:sess-42:about:0"].text == "Senior Backend Engineer at Northwind Health"
    assert chunks["jd:sess-42:about:1"].text.startswith("We build software")


def test_jd_metadata():
    for c in split_jd("user-a", "sess-42", 1, read("jd_backend.txt")):
        assert c.metadata == {
            "user_id": "user-a",
            "session_id": "sess-42",
            "source_type": "jd",
            "version": 1,
            "chunk_id": c.chunk_id,
        }


def test_jd_header():
    assert read_jd_header(read("jd_backend.txt")) == ("Senior Backend Engineer", "Northwind Health")
    assert read_jd_header(read("jd_labeled.txt")) == ("Data Engineer", "Contoso Analytics")
    assert read_jd_header(read("jd_no_company.txt")) == ("Platform Engineer", "")
