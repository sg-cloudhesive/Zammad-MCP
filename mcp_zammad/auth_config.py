"""Optional inbound OAuth that proxies sign-in to Zammad's Doorkeeper provider."""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass

from fastmcp.server.auth import AccessToken, OAuthProxy, TokenVerifier

logger = logging.getLogger(__name__)

# Zammad's Doorkeeper only supports the "full" scope.
ZAMMAD_OAUTH_SCOPES: list[str] = ["full"]


class PassthroughTokenVerifier(TokenVerifier):
    """Token verifier that trusts upstream tokens obtained via OAuthProxy.

    OAuthProxy acquires upstream tokens through a legitimate OAuth authorization
    code exchange.  Re-verifying the token on every request is unnecessary when
    the upstream provider is trusted and token expiry is already tracked by
    OAuthProxy.  This verifier simply wraps the raw token string in an
    ``AccessToken`` so that downstream code (e.g., ``get_access_token().token``)
    can forward it to the upstream API.
    """

    def __init__(self) -> None:
        # Declaring required_scopes ensures OAuthProxy advertises them AND
        # assigns them to dynamically registered clients (DCR).  Without this,
        # clients get an empty scope during registration and their authorization
        # requests are rejected with "Client was not registered with scope …".
        super().__init__(required_scopes=ZAMMAD_OAUTH_SCOPES)

    async def verify_token(self, token: str) -> AccessToken | None:
        """Return an AccessToken that carries the upstream token verbatim."""
        # expires_at is nominal; OAuthProxy manages actual token refresh.
        return AccessToken(
            token=token,
            client_id="upstream",
            scopes=ZAMMAD_OAUTH_SCOPES,
            expires_at=int(time.time()) + 3600,
        )


@dataclass
class AuthConfig:
    """Configuration for OAuth authentication via Zammad's Doorkeeper provider.

    When configured, the MCP server uses FastMCP's OAuthProxy to authenticate
    users through Zammad's built-in OAuth2 authorization server (Doorkeeper).
    Zammad's login page may offer third-party sign-in options (Google, GitHub,
    etc.) depending on the Zammad instance's configuration — that is entirely
    controlled by the Zammad admin, not by this MCP server.

    The resulting Zammad bearer token is forwarded to the Zammad API so that
    each user acts under their own identity.

    The OAuth endpoints (``/oauth/authorize``, ``/oauth/token``) are derived
    from ``ZAMMAD_URL`` automatically — Zammad's Doorkeeper always uses these
    fixed paths.

    Attributes:
        client_id: OAuth client ID from a Zammad OAuth application.
        client_secret: OAuth client secret from the Zammad OAuth application.
        zammad_base_url: Zammad instance base URL (without ``/api/v1``).
        base_url: Public URL of this MCP server (used for OAuth callbacks).
    """

    client_id: str | None = None
    client_secret: str | None = None
    zammad_base_url: str | None = None
    base_url: str | None = None

    @classmethod
    def from_env(cls) -> AuthConfig:
        """Create configuration from environment variables.

        Environment Variables:
            MCP_AUTH_CLIENT_ID: Zammad OAuth application client ID.
            MCP_AUTH_CLIENT_SECRET: Zammad OAuth application client secret.
            MCP_AUTH_BASE_URL: Public URL of this MCP server for callbacks.
            ZAMMAD_URL: Zammad instance URL (used to derive OAuth endpoints).

        Returns:
            AuthConfig instance (all None means auth disabled).
        """
        zammad_url = os.getenv("ZAMMAD_URL", "")
        zammad_base = zammad_url.rstrip("/").removesuffix("/api/v1").rstrip("/") or None

        return cls(
            client_id=os.getenv("MCP_AUTH_CLIENT_ID"),
            client_secret=os.getenv("MCP_AUTH_CLIENT_SECRET"),
            zammad_base_url=zammad_base,
            base_url=os.getenv("MCP_AUTH_BASE_URL"),
        )

    @property
    def enabled(self) -> bool:
        """Whether authentication is configured.

        Auth is considered enabled when at least one auth-related env var is set.
        This allows ``validate()`` to report all missing variables at once rather
        than silently doing nothing.
        """
        return any([self.client_id, self.client_secret, self.base_url])

    def validate(self) -> None:
        """Validate configuration.

        Raises:
            ValueError: If some auth fields are set but required fields are missing.
        """
        if not self.enabled:
            return

        missing = []
        if not self.client_id:
            missing.append("MCP_AUTH_CLIENT_ID")
        if not self.client_secret:
            missing.append("MCP_AUTH_CLIENT_SECRET")
        if not self.zammad_base_url:
            missing.append("ZAMMAD_URL")
        if not self.base_url:
            missing.append("MCP_AUTH_BASE_URL")
        if missing:
            raise ValueError(f"OAuth authentication requires: {', '.join(missing)}")

    def create_auth_provider(self) -> OAuthProxy | None:
        """Create an OAuthProxy pointing at Zammad's Doorkeeper endpoints.

        Returns:
            An OAuthProxy instance, or None if auth is not configured.

        Raises:
            ValueError: If configuration is invalid.
        """
        if not self.enabled:
            return None

        self.validate()
        # validate() guarantees these; the explicit check narrows the types and,
        # unlike assert, survives python -O.
        if not (self.zammad_base_url and self.client_id and self.client_secret and self.base_url):
            raise ValueError("OAuth configuration is incomplete")

        authorize_url = f"{self.zammad_base_url}/oauth/authorize"
        token_url = f"{self.zammad_base_url}/oauth/token"

        auth_provider = OAuthProxy(
            upstream_authorization_endpoint=authorize_url,
            upstream_token_endpoint=token_url,
            upstream_client_id=self.client_id,
            upstream_client_secret=self.client_secret,
            token_verifier=PassthroughTokenVerifier(),
            base_url=self.base_url,
            # Advertise Zammad's supported scopes so MCP clients don't
            # request OIDC scopes (email, profile, openid) that Zammad
            # would reject.
            valid_scopes=ZAMMAD_OAUTH_SCOPES,
            # Claude.ai identifies itself with a Client ID Metadata Document (an
            # https client_id URL) instead of dynamic client registration.
            enable_cimd=True,
        )
        logger.info("Configured OAuth proxy → %s", authorize_url)
        return auth_provider
