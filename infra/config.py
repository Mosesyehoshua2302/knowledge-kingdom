"""Deployment settings read from CDK context (cdk.json or -c key=value)."""
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from constructs import Construct

_ENV_NAME = re.compile(r"^[a-z][a-z0-9-]{1,15}$")
_ORIGIN = re.compile(r"^https://[a-z0-9.-]+(:\d+)?$")


@dataclass(frozen=True)
class Config:
    env_name: str
    model_id: str
    embedding_model_id: str
    embedding_dimensions: int
    callback_urls: list = field(default_factory=list)
    logout_urls: list = field(default_factory=list)
    domain_prefix: str = ""
    # {"client_id": "...", "secret_name": "<Secrets Manager name>"}
    google: dict = field(default_factory=dict)
    # Keep Cognito's own username and password sign-in next to any external provider.
    password_sign_in: bool = True
    # [{"name", "issuer_url", "client_id", "secret_name"}]
    oidc_providers: list = field(default_factory=list)
    # [{"name", "metadata_url"}]
    saml_providers: list = field(default_factory=list)
    # When true, the indexer starts ProvisionSession once a JD is indexed. Off until the specialists are deployed.
    provision_on_index: bool = False
    # Where the web app is served, e.g. "https://d111111abcdef8.cloudfront.net". Empty until the
    # hosting stack has been deployed once and its domain is known.
    web_origin: str = ""
    # Guardrail thresholds, strict by default. A higher grounding threshold means generated text must be
    # better supported by the retrieved chunks. Filter strength is NONE, LOW, MEDIUM or HIGH.
    guardrail_grounding_threshold: float = 0.8
    guardrail_relevance_threshold: float = 0.5
    guardrail_filter_strength: str = "HIGH"
    # Turns on the Technical card validation step. Keep false until the Tavily key is in the secret.
    technical_validation: bool = False
    # Reserved concurrency for the web search Lambda, which caps how many Tavily calls run at once.
    # 0 means none is reserved. Lambda needs at least 10 executions left unreserved in the account,
    # so a new account with the default limit of 10 cannot reserve any. Set it only after a quota increase.
    search_concurrency: int = 0

    @property
    def prefix(self) -> str:
        return f"interview-coach-{self.env_name}"

    def _with_web(self, urls: list) -> list:
        extra = f"{self.web_origin}/" if self.web_origin else None
        return list(urls) + ([extra] if extra and extra not in urls else [])

    @property
    def app_callback_urls(self) -> list:
        """Hosted UI callback URLs: the configured ones plus the web app's own origin."""
        return self._with_web(self.callback_urls)

    @property
    def app_logout_urls(self) -> list:
        return self._with_web(self.logout_urls)

    @property
    def browser_origins(self) -> list:
        """Origins the browser app runs on, for the documents bucket's CORS rule."""
        origins = []
        for url in self.app_callback_urls:
            parts = urlsplit(url)
            origin = f"{parts.scheme}://{parts.netloc}"
            if parts.scheme in ("http", "https") and parts.netloc and origin not in origins:
                origins.append(origin)
        return origins


def _flag(value) -> bool:
    """Context set with -c arrives as a string ("true"); cdk.json gives a real boolean."""
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes", "on")
    return bool(value)
def load_config(scope: Construct) -> Config:
    def ctx(key, default=None):
        value = scope.node.try_get_context(key)
        return default if value is None else value

    env_name = ctx("env_name")
    model_id = ctx("model_id")
    if not env_name or not _ENV_NAME.match(str(env_name)):
        raise ValueError("context 'env_name' must be lowercase letters, digits or '-' (2-16 chars)")
    if not model_id:
        raise ValueError("context 'model_id' is required")
    web_origin = str(ctx("web_origin", "") or "").strip().rstrip("/").lower()
    if web_origin and not _ORIGIN.match(web_origin):
        raise ValueError("context 'web_origin' must look like https://d111111abcdef8.cloudfront.net")
    grounding = float(ctx("guardrail_grounding_threshold", 0.8))
    relevance = float(ctx("guardrail_relevance_threshold", 0.5))
    strength = str(ctx("guardrail_filter_strength", "HIGH")).upper()
    if not (0 <= grounding < 1 and 0 <= relevance < 1):
        raise ValueError("guardrail thresholds must be at least 0 and below 1")
    if strength not in ("NONE", "LOW", "MEDIUM", "HIGH"):
        raise ValueError("context 'guardrail_filter_strength' must be NONE, LOW, MEDIUM or HIGH")
    search_concurrency = int(ctx("search_concurrency", 0))
    if search_concurrency < 0:
        raise ValueError("context 'search_concurrency' must be 0 (none reserved) or more")
    return Config(
        env_name=env_name,
        model_id=model_id,
        embedding_model_id=ctx("embedding_model_id", "amazon.titan-embed-text-v2:0"),
        embedding_dimensions=int(ctx("embedding_dimensions", 1024)),
        callback_urls=list(ctx("callback_urls", [])),
        logout_urls=list(ctx("logout_urls", [])),
        domain_prefix=ctx("domain_prefix", "") or "",
        google=dict(ctx("google", {})),
        password_sign_in=_flag(ctx("password_sign_in", True)),
        oidc_providers=list(ctx("oidc_providers", [])),
        saml_providers=list(ctx("saml_providers", [])),
        provision_on_index=_flag(ctx("provision_on_index", False)),
        web_origin=web_origin,
        guardrail_grounding_threshold=grounding,
        guardrail_relevance_threshold=relevance,
        guardrail_filter_strength=strength,
        technical_validation=_flag(ctx("technical_validation", False)),
        search_concurrency=search_concurrency,
    )
