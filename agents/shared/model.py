"""Claude through the Bedrock Converse API, behind the `complete(system, user) -> str` interface.

The model id comes from an environment variable named by the caller, so each
agent's runtime sets its own. Tests and local runs pass a stub with the same method.
"""
import os


class BedrockModel:
    def __init__(self, env_var: str, model_id: str | None = None, max_tokens: int = 6000):
        self.model_id = model_id or os.environ[env_var]
        self.max_tokens = max_tokens

    def complete(self, system: str, user: str) -> str:
        import boto3

        out = boto3.client("bedrock-runtime").converse(
            modelId=self.model_id,
            system=[{"text": system}],
            messages=[{"role": "user", "content": [{"text": user}]}],
            inferenceConfig={"temperature": 0, "maxTokens": self.max_tokens},
        )
        return out["output"]["message"]["content"][0]["text"]
