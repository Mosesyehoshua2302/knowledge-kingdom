#!/usr/bin/env python3
import os

import aws_cdk as cdk

from stacks import build_app


def main() -> None:
    app = cdk.App()
    env = cdk.Environment(
        account=os.environ.get("CDK_DEFAULT_ACCOUNT"),
        region=os.environ.get("CDK_DEFAULT_REGION"),
    )
    build_app(app, env=env, nag=True)
    app.synth()


if __name__ == "__main__":
    main()
