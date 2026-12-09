"""Scope lint: every public data access function takes user_id as its first parameter.

Checked files: agents/shared/state.py, agents/shared/retrieval.py, services/**/store.py and
services/**/data*.py. A public function is one without a leading underscore. Run it with
`python tests/lint_user_scope.py`; it exits 1 and lists each offender.
"""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Public functions that are allowed to skip user_id, each with the reason. Keep this short.
# use_tenant is not listed: it takes user_id first, so it passes on its own.
ALLOWED = {
    "now": "returns the clock, touches no data",
    "find_card": "pure search inside a session dict the caller already read for its own user",
    "has_follow_up": "pure check on a session dict the caller already read for its own user",
    "table": "returns the table handle under the current tenant credentials, reads and writes nothing",
    "grading_table": "returns the table handle under the current tenant credentials, reads and writes nothing",
}

SCOPE = ("user_id",)


def files(root: Path = ROOT) -> list[Path]:
    found = [root / "agents/shared/state.py", root / "agents/shared/retrieval.py"]
    services = root / "services"
    if services.is_dir():
        found += sorted(p for p in services.rglob("store.py") if ".venv" not in p.parts and "tests" not in p.parts)
        found += sorted(p for p in services.rglob("data*.py") if ".venv" not in p.parts and "tests" not in p.parts)
    return [p for p in found if p.exists()]


def check_file(path: Path, allowed: dict = ALLOWED) -> list[str]:
    """Problems in one file, as `path:line name: reason`."""
    problems = []
    tree = ast.parse(path.read_text(), filename=str(path))
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or node.name.startswith("_"):
            continue
        if node.name in allowed:
            continue
        args = node.args
        first = (args.posonlyargs + args.args)
        if not first or first[0].arg not in SCOPE:
            got = first[0].arg if first else "no parameters"
            problems.append(f"{path}:{node.lineno} {node.name}: first parameter is {got}, it must be user_id")
    return problems


def check(root: Path = ROOT, allowed: dict = ALLOWED) -> list[str]:
    out = []
    for path in files(root):
        out += check_file(path, allowed)
    return out


def main() -> int:
    problems = check()
    for line in problems:
        print(line)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
