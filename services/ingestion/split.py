"""Section splitters for resumes and job descriptions.

Chunk ids double as `context_pointer` values, so they must stay stable for the
same input:
  resume:v{n}:experience:{role_idx}            role header
  resume:v{n}:experience:{role_idx}:bullet:{i} one bullet
  jd:{session_id}:requirements:{i}
"""
import re
from dataclasses import dataclass, field

BULLETS = ("-", "*", "•", "–", "·", "▪", "●", "◦")

RESUME_HEADINGS = {
    "experience": "experience",
    "work experience": "experience",
    "professional experience": "experience",
    "employment history": "experience",
    "work history": "experience",
    "projects": "projects",
    "personal projects": "projects",
    "selected projects": "projects",
    "education": "education",
    "skills": "skills",
    "technical skills": "skills",
    "summary": "summary",
    "professional summary": "summary",
    "profile": "summary",
    "certifications": "certifications",
    "awards": "awards",
}
# Sections whose entries have a header line followed by bullets.
ROLE_SECTIONS = ("experience", "projects")

JD_HEADINGS = {
    "requirements": "requirements",
    "qualifications": "requirements",
    "minimum qualifications": "requirements",
    "preferred qualifications": "requirements",
    "basic qualifications": "requirements",
    "what you'll need": "requirements",
    "what you will need": "requirements",
    "what we're looking for": "requirements",
    "must have": "requirements",
    "nice to have": "requirements",
    "skills": "requirements",
    "responsibilities": "responsibilities",
    "key responsibilities": "responsibilities",
    "what you'll do": "responsibilities",
    "what you will do": "responsibilities",
    "duties": "responsibilities",
    "about": "about",
    "about us": "about",
    "about the company": "about",
    "about the role": "about",
    "about the job": "about",
    "overview": "about",
    "who we are": "about",
    "benefits": "about",
    "perks": "about",
}


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    text: str
    metadata: dict = field(default_factory=dict)


def _heading(line: str, table: dict) -> str | None:
    key = line.strip().rstrip(":").strip().lower()
    if key in table:
        return table[key]
    # "About Northwind Health" in a JD is the about section.
    if table is JD_HEADINGS and key.startswith("about ") and len(key) <= 60 and not key.endswith("."):
        return "about"
    return None


def _is_bullet(line: str) -> bool:
    return line.lstrip().startswith(BULLETS) and len(line.strip()) > 1


def _strip_bullet(line: str) -> str:
    return line.strip().lstrip("".join(BULLETS)).strip()


def _sections(text: str, table: dict, default: str) -> list[tuple[str, list[str]]]:
    """Group lines under the known headings. Lines before any heading go to `default`."""
    out: list[tuple[str, list[str]]] = [(default, [])]
    for raw in text.split("\n"):
        line = raw.rstrip()
        name = _heading(line, table) if line.strip() else None
        if name:
            out.append((name, []))
        else:
            out[-1][1].append(line)
    return out


def _resume_metadata(user_id: str, version: int, chunk_id: str) -> dict:
    return {"user_id": user_id, "source_type": "resume", "version": version, "chunk_id": chunk_id}


def split_resume(user_id: str, version: int, text: str) -> list[Chunk]:
    """Split a resume into role, project and bullet chunks, plus one chunk per other entry.

    Text before the first heading (name and contact details) is not indexed.
    """
    chunks: list[Chunk] = []
    counters: dict[str, int] = {}
    sections = _sections(text, RESUME_HEADINGS, "header")
    if len(sections) == 1:
        # No known headings at all: index the whole text under one "general" section.
        _split_paragraphs(chunks, user_id, version, sections[0][1])
        return chunks
    for name, lines in sections:
        if name == "header":
            continue
        if name in ROLE_SECTIONS:
            _split_roles(chunks, user_id, version, name, lines, counters)
        else:
            _split_entries(chunks, user_id, version, name, lines, counters)
    return chunks


def _split_paragraphs(chunks, user_id, version, lines) -> None:
    """One chunk per bullet or blank-line separated paragraph, ids `resume:v{n}:general:{i}`."""
    entries: list[str] = []
    para: list[str] = []
    for line in lines:
        if not line.strip():
            if para:
                entries.append(" ".join(para))
                para = []
        elif _is_bullet(line):
            if para:
                entries.append(" ".join(para))
                para = []
            entries.append(_strip_bullet(line))
        else:
            para.append(line.strip())
    if para:
        entries.append(" ".join(para))
    for i, entry in enumerate(entries):
        cid = f"resume:v{version}:general:{i}"
        chunks.append(Chunk(cid, entry, _resume_metadata(user_id, version, cid)))


def _split_roles(chunks, user_id, version, section, lines, counters) -> None:
    roles: list[dict] = []
    for line in lines:
        if not line.strip():
            continue
        if _is_bullet(line):
            if not roles:
                roles.append({"header": [], "bullets": []})
            roles[-1]["bullets"].append(_strip_bullet(line))
        elif roles and roles[-1]["bullets"] and (line[:1].isspace() or line.strip()[:1].islower()):
            roles[-1]["bullets"][-1] += " " + line.strip()  # wrapped bullet line
        elif roles and not roles[-1]["bullets"]:
            roles[-1]["header"].append(line.strip())
        else:
            roles.append({"header": [line.strip()], "bullets": []})
    start = counters.get(section, 0)
    for offset, role in enumerate(roles):
        idx = start + offset
        header = " | ".join(role["header"])
        base = f"resume:v{version}:{section}:{idx}"
        if header:
            chunks.append(Chunk(base, header, _resume_metadata(user_id, version, base)))
        for i, bullet in enumerate(role["bullets"]):
            cid = f"{base}:bullet:{i}"
            body = f"{header}\n{bullet}" if header else bullet
            chunks.append(Chunk(cid, body, _resume_metadata(user_id, version, cid)))
    counters[section] = start + len(roles)


def _split_entries(chunks, user_id, version, section, lines, counters) -> None:
    entries = []
    for line in lines:
        if line.strip():
            entries.append(_strip_bullet(line) if _is_bullet(line) else line.strip())
    start = counters.get(section, 0)
    for offset, entry in enumerate(entries):
        cid = f"resume:v{version}:{section}:{start + offset}"
        chunks.append(Chunk(cid, entry, _resume_metadata(user_id, version, cid)))
    counters[section] = start + len(entries)


def split_jd(user_id: str, session_id: str, version: int, text: str) -> list[Chunk]:
    """Split a job description into one chunk per bullet or line, by section."""
    chunks: list[Chunk] = []
    counters: dict[str, int] = {}
    for name, lines in _sections(text, JD_HEADINGS, "about"):
        items = []
        for line in lines:
            if line.strip():
                items.append(_strip_bullet(line) if _is_bullet(line) else line.strip())
        start = counters.get(name, 0)
        for offset, item in enumerate(items):
            cid = f"jd:{session_id}:{name}:{start + offset}"
            meta = {
                "user_id": user_id,
                "session_id": session_id,
                "source_type": "jd",
                "version": version,
                "chunk_id": cid,
            }
            chunks.append(Chunk(cid, item, meta))
        counters[name] = start + len(items)
    return chunks


_TITLE_LABEL = re.compile(r"^(?:job\s+)?title\s*:\s*(.+)$", re.I)
_COMPANY_LABEL = re.compile(r"^company(?:\s+name)?\s*:\s*(.+)$", re.I)
_ABOUT_COMPANY = re.compile(r"^about\s+(?!us\b|the\b|this\b|you\b)(.+?):?$", re.I)
_TITLE_AT = re.compile(r"^(.{3,80}?)\s+at\s+(.{2,60})$", re.I)


def read_jd_header(text: str) -> tuple[str, str]:
    """Best-effort `(job_title, company)` from a JD. Either may be an empty string."""
    title = company = ""
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    for line in lines[:15]:
        m = _TITLE_LABEL.match(line)
        if m and not title:
            title = m[1].strip()
        m = _COMPANY_LABEL.match(line)
        if m and not company:
            company = m[1].strip()
    if not title and lines:
        first = lines[0]
        if len(first) <= 80 and not _heading(first, JD_HEADINGS) and not first.endswith("."):
            m = _TITLE_AT.match(first)
            if m:
                title = m[1].strip()
                company = company or m[2].strip()
            else:
                title = first
    if not company:
        for line in lines:
            m = _ABOUT_COMPANY.match(line)
            if m and len(line) <= 60 and line.strip().rstrip(":").lower() not in JD_HEADINGS:
                company = m[1].strip()
                break
    return title, company
