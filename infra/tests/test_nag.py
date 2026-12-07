"""cdk-nag AwsSolutions must pass. Every acknowledged rule carries a reason."""
import aws_cdk as cdk
import pytest
from aws_cdk import aws_s3 as s3
from cdk_nag import AwsSolutionsChecks

import nag
from conftest import ENV, make_app
from stacks import build_app


def test_app_passes_aws_solutions(tmp_path):
    app = make_app()
    app.node.set_context("@aws-cdk/core:outdir", str(tmp_path))
    build_app(app, env=ENV, nag=True)
    app.synth()  # raises ValidationFailed on any unacknowledged finding


def test_nag_fails_an_unsafe_resource(tmp_path):
    app = cdk.App(outdir=str(tmp_path))
    stack = cdk.Stack(app, "Unsafe", env=ENV)
    s3.Bucket(stack, "Open")
    cdk.Validations.of(app).add_plugins(AwsSolutionsChecks(app))
    with pytest.raises(Exception, match="AwsSolutions-S10"):
        app.synth()


def test_acknowledge_needs_a_reason():
    stack = cdk.Stack(cdk.App(), "S")
    with pytest.raises(ValueError):
        nag.acknowledge(stack, "AwsSolutions-S1", "  ")
