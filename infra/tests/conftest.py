import json
import os
import sys
from pathlib import Path

# Context set by the CDK CLI would override the test context below.
for var in ("CDK_CONTEXT_JSON", "CDK_OUTDIR"):
    os.environ.pop(var, None)

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Template

INFRA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(INFRA))

from stacks import build_app  # noqa: E402

ENV = cdk.Environment(account="111111111111", region="us-east-1")


def base_context() -> dict:
    return json.loads((INFRA / "cdk.json").read_text())["context"]


def make_app(**overrides) -> cdk.App:
    ctx = base_context()
    # Skip Lambda asset bundling (pip) in unit tests; assets hash the source.
    ctx["aws:cdk:bundling-stacks"] = []
    ctx.update(overrides)
    return cdk.App(context=ctx)


@pytest.fixture(scope="session")
def built():
    """Every stack from one app, with cdk-nag attached."""
    app = make_app()
    stacks = build_app(app, env=ENV, nag=True)
    templates = {name: Template.from_stack(stack) for name, stack in stacks.items()}
    return app, stacks, templates


@pytest.fixture(scope="session")
def templates(built):
    return built[2]
