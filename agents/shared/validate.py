"""Schema and source checks for agent output. Nothing is written to state before this passes."""
import functools
import json
import re
from pathlib import Path

import jsonschema
from referencing import Registry, Resource

SCHEMA_DIR = Path(__file__).parent / "schemas"
# Gap analysis lists whose items carry a `source` chunk id.
SOURCED_LISTS = ("matched_skills", "critical_gaps", "verification_points", "competencies")


class SchemaError(ValueError):
    """Output is not valid JSON, fails the schema, or cites an unknown source."""


@functools.lru_cache(maxsize=None)
def _registry() -> Registry:
    """Schemas with an $id can be referenced by other schemas in the folder."""
    registry = Registry()
    for path in SCHEMA_DIR.glob("*.schema.json"):
        doc = json.loads(path.read_text())
        if "$id" in doc:
            registry = registry.with_resource(doc["$id"], Resource.from_contents(doc))
    return registry


@functools.lru_cache(maxsize=None)
def _validator(schema_name: str) -> jsonschema.Draft202012Validator:
    path = SCHEMA_DIR / f"{schema_name}.schema.json"
    if not path.is_file():
        raise SchemaError(f"unknown schema: {schema_name}")
    return jsonschema.Draft202012Validator(json.loads(path.read_text()), registry=_registry())


_FENCE = re.compile(r"\A\s*```(?:json)?[ \t]*\n(.*)\n[ \t]*```\s*\Z", re.DOTALL | re.IGNORECASE)


def parse_json(text: str) -> object:
    """Parse model output.

    Claude Sonnet 4.6 wraps JSON in one Markdown code fence even when told not to, so a
    single outer ```json fence is removed first. Anything else stays strict: prose before or
    after the JSON, or text outside the fence, is rejected.
    """
    if isinstance(text, str):
        fenced = _FENCE.match(text)
        if fenced:
            text = fenced.group(1)
    try:
        return json.loads(text)
    except (TypeError, ValueError) as exc:
        raise SchemaError(f"output is not valid JSON: {exc}") from exc


def _describe(err: jsonschema.ValidationError) -> str:
    where = "/".join(str(p) for p in err.absolute_path) or "(root)"
    return f"{where}: {err.message}"


def validate(schema_name: str, payload: object, allowed_sources: set[str] | frozenset[str] | None = None) -> object:
    """Check `payload` against the named schema and return it unchanged.

    For gap analysis, pass `allowed_sources` (the chunk ids retrieved in this
    run) to also reject any item whose `source` is not in that set.
    """
    validator = _validator(schema_name)
    errors = list(validator.iter_errors(payload))
    if errors:
        # oneOf hides the useful error; report the deepest one from the closest branch.
        top = errors[0]
        detail = max(top.context, key=lambda e: len(list(e.absolute_path))) if top.context else top
        raise SchemaError(f"{schema_name} schema: {_describe(detail)}")
    if allowed_sources is not None and "error" not in payload:
        _check_sources(payload, allowed_sources)
    return payload


def _check_sources(payload: dict, allowed: set[str] | frozenset[str]) -> None:
    for name in SOURCED_LISTS:
        for i, item in enumerate(payload[name]):
            if item["source"] not in allowed:
                raise SchemaError(f"{name}/{i}/source: {item['source']!r} is not a retrieved chunk id")


MAX_TITLE_CHARS = 80


def clean_title(value) -> str:
    """The session title as stored: plain text, trimmed, 1 to 80 characters, no control characters.

    Raises ValueError, with a message fit to show the user, for anything else.
    """
    if not isinstance(value, str):
        raise ValueError("title must be text")
    title = value.strip()
    if not title:
        raise ValueError("title cannot be empty")
    if len(title) > MAX_TITLE_CHARS:
        raise ValueError(f"title can be at most {MAX_TITLE_CHARS} characters")
    if any(ord(c) < 32 or 127 <= ord(c) < 160 or c in "\u2028\u2029" for c in title):
        raise ValueError("title cannot contain control characters")
    return title
