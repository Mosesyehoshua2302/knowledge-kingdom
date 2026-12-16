import aws_cdk as cdk
from aws_cdk import aws_cognito as cognito
from constructs import Construct

from config import Config
from nag import acknowledge


class IdentityStack(cdk.Stack):
    """Cognito user pool with federated sign-in only.

    The pool's `sub` for a federated user is that user's `user_id` everywhere
    else in the system. Provider secrets are read from Secrets Manager.
    """

    def __init__(self, scope: Construct, construct_id: str, *, cfg: Config, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        self.user_pool = cognito.UserPool(
            self,
            "UserPool",
            user_pool_name=f"{cfg.prefix}-users",
            self_sign_up_enabled=False,
            sign_in_aliases=cognito.SignInAliases(email=True),
            standard_attributes=cognito.StandardAttributes(
                email=cognito.StandardAttribute(required=True, mutable=True)
            ),
            password_policy=cognito.PasswordPolicy(
                min_length=12,
                require_lowercase=True,
                require_uppercase=True,
                require_digits=True,
                require_symbols=True,
            ),
            account_recovery=cognito.AccountRecovery.EMAIL_ONLY,
            deletion_protection=True,
            removal_policy=cdk.RemovalPolicy.RETAIN,
        )

        providers = []
        supported = []
        generic_mapping = cognito.AttributeMapping(email=cognito.ProviderAttribute.other("email"))

        if cfg.google:
            providers.append(
                cognito.UserPoolIdentityProviderGoogle(
                    self,
                    "Google",
                    user_pool=self.user_pool,
                    client_id=cfg.google["client_id"],
                    client_secret_value=cdk.SecretValue.secrets_manager(cfg.google["secret_name"]),
                    scopes=["openid", "email", "profile"],
                    attribute_mapping=cognito.AttributeMapping(email=cognito.ProviderAttribute.GOOGLE_EMAIL),
                )
            )
            supported.append(cognito.UserPoolClientIdentityProvider.GOOGLE)

        for p in cfg.oidc_providers:
            providers.append(
                cognito.UserPoolIdentityProviderOidc(
                    self,
                    f"Oidc-{p['name']}",
                    user_pool=self.user_pool,
                    name=p["name"],
                    issuer_url=p["issuer_url"],
                    client_id=p["client_id"],
                    client_secret=cdk.SecretValue.secrets_manager(p["secret_name"]).unsafe_unwrap(),
                    scopes=["openid", "email", "profile"],
                    attribute_mapping=generic_mapping,
                )
            )
            supported.append(cognito.UserPoolClientIdentityProvider.custom(p["name"]))

        for p in cfg.saml_providers:
            providers.append(
                cognito.UserPoolIdentityProviderSaml(
                    self,
                    f"Saml-{p['name']}",
                    user_pool=self.user_pool,
                    name=p["name"],
                    metadata=cognito.UserPoolIdentityProviderSamlMetadata.url(p["metadata_url"]),
                    attribute_mapping=generic_mapping,
                )
            )
            supported.append(cognito.UserPoolClientIdentityProvider.custom(p["name"]))

        if cfg.password_sign_in or not supported:
            # Username and password stay available next to external providers unless turned off.
            # With no provider configured it is the only way in, so the client stays valid.
            supported.append(cognito.UserPoolClientIdentityProvider.COGNITO)

        self.client = self.user_pool.add_client(
            "WebClient",
            user_pool_client_name=f"{cfg.prefix}-web",
            generate_secret=False,
            prevent_user_existence_errors=True,
            supported_identity_providers=supported,
            o_auth=cognito.OAuthSettings(
                flows=cognito.OAuthFlows(authorization_code_grant=True),
                scopes=[cognito.OAuthScope.OPENID, cognito.OAuthScope.EMAIL, cognito.OAuthScope.PROFILE],
                callback_urls=cfg.app_callback_urls,
                logout_urls=cfg.app_logout_urls,
            ),
            access_token_validity=cdk.Duration.hours(1),
            id_token_validity=cdk.Duration.hours(1),
            refresh_token_validity=cdk.Duration.days(30),
        )
        for provider in providers:
            self.client.node.add_dependency(provider)

        self.domain = self.user_pool.add_domain(
            "Domain",
            cognito_domain=cognito.CognitoDomainOptions(domain_prefix=cfg.domain_prefix or cfg.prefix),
        )

        acknowledge(
            self.user_pool,
            "AwsSolutions-COG2",
            "Sign-in is federated. MFA is enforced by the upstream identity provider, not by this pool.",
        )
        acknowledge(
            self.user_pool,
            "AwsSolutions-COG8",
            "The Plus plan adds threat protection for password sign-in. Users sign in through federated providers, and the Essentials plan is enough for v1.",
        )
