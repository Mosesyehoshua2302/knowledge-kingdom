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
    # [{"name", "issuer_url", "client_id", "secret_name"}]
    oidc_providers: list = field(default_factory=list)
    # [{"name", "metadata_url"}]
    saml_providers: list = field(default_factory=list)
    # When true, the indexer starts ProvisionSession once a JD is indexed. Off until the specialists are deployed.
    provision_on_index: bool = False
    # Where the web app is served, e.g. "https://d111111abcdef8.cloudfront.net". Empty until the
    # hosting stack has been deployed once and its domain is known.
    web_origin: str = ""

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
    return Config(
        env_name=env_name,
        model_id=model_id,
        embedding_model_id=ctx("embedding_model_id", "amazon.titan-embed-text-v2:0"),
        embedding_dimensions=int(ctx("embedding_dimensions", 1024)),
        callback_urls=list(ctx("callback_urls", [])),
        logout_urls=list(ctx("logout_urls", [])),
        domain_prefix=ctx("domain_prefix", "") or "",
        google=dict(ctx("google", {})),
        oidc_providers=list(ctx("oidc_providers", [])),
        saml_providers=list(ctx("saml_providers", [])),
        provision_on_index=_flag(ctx("provision_on_index", False)),
        web_origin=web_origin,
    )
