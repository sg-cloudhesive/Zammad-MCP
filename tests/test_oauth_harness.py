"""Remote-harness sign-in contract for the optional OAuth mode.

Claude.ai and the other Claude apps discover the authorization server from a 401,
then identify themselves with a Client ID Metadata Document (CIMD) or dynamic
client registration as a public client. These tests drive the HTTP routes the
harness calls. The CIMD fetch is the only network boundary and is replaced with
a fixed document.
"""

import base64
import hashlib
import json
from collections.abc import Iterator
from unittest.mock import patch
from urllib.parse import urlparse

import pytest
from fastmcp.server.auth.ssrf import SSRFFetchResponse
from starlette.testclient import TestClient

from mcp_zammad.server import ZammadMCPServer

PUBLIC_URL = "https://mcp.example.com"
CLAUDE_CLIENT_ID = "https://claude.ai/oauth/mcp-oauth-client-metadata"
CLAUDE_CALLBACK = "https://claude.ai/api/mcp/auth_callback"
CLAUDE_METADATA = {
    "client_id": CLAUDE_CLIENT_ID,
    "client_name": "Claude",
    "client_uri": "https://claude.ai",
    "redirect_uris": [CLAUDE_CALLBACK],
    "grant_types": ["authorization_code", "refresh_token"],
    "response_types": ["code"],
    "token_endpoint_auth_method": "none",
}


async def _serve_claude_metadata(url: str, **_kwargs: object) -> SSRFFetchResponse:
    """Return Claude.ai's published client metadata for its client id URL."""
    assert url == CLAUDE_CLIENT_ID
    return SSRFFetchResponse(content=json.dumps(CLAUDE_METADATA).encode(), status_code=200, headers={})


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """Serve the MCP app with OAuth on, as a harness on the public internet sees it."""
    monkeypatch.setenv("ZAMMAD_URL", "https://zammad.example.com/api/v1")
    monkeypatch.setenv("MCP_TRANSPORT", "http")
    monkeypatch.setenv("MCP_AUTH_CLIENT_ID", "zammad-app-uid")
    monkeypatch.setenv("MCP_AUTH_CLIENT_SECRET", "zammad-app-value")
    monkeypatch.setenv("MCP_AUTH_BASE_URL", PUBLIC_URL)
    app = ZammadMCPServer().mcp.http_app(path="/mcp")
    with (
        patch("fastmcp.server.auth.cimd.ssrf_safe_fetch_response", _serve_claude_metadata),
        TestClient(app, base_url=PUBLIC_URL, follow_redirects=False) as client,
    ):
        yield client


def _authorize_params(redirect_uri: str) -> dict[str, str]:
    """Build the authorization request a public PKCE client sends."""
    challenge = base64.urlsafe_b64encode(hashlib.sha256(b"v" * 64).digest()).rstrip(b"=").decode()
    return {
        "response_type": "code",
        "client_id": CLAUDE_CLIENT_ID,
        "redirect_uri": redirect_uri,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": "harness-state",
        "resource": f"{PUBLIC_URL}/mcp",
    }


def test_unauthenticated_request_points_at_protected_resource_metadata(harness: TestClient) -> None:
    """A 401 from /mcp names the metadata document whose resource is the connector URL."""
    response = harness.get("/mcp")
    metadata_url = f"{PUBLIC_URL}/.well-known/oauth-protected-resource/mcp"

    assert response.status_code == 401
    assert f'resource_metadata="{metadata_url}"' in response.headers["www-authenticate"]
    document = harness.get(urlparse(metadata_url).path).json()
    assert document["resource"] == f"{PUBLIC_URL}/mcp"
    assert document["authorization_servers"][0].rstrip("/") == PUBLIC_URL


def test_authorization_server_metadata_allows_claude_published_identity(harness: TestClient) -> None:
    """Claude.ai uses its metadata document only when CIMD and public clients are both advertised."""
    metadata = harness.get("/.well-known/oauth-authorization-server").json()

    assert metadata["client_id_metadata_document_supported"] is True
    assert "none" in metadata["token_endpoint_auth_methods_supported"]
    assert metadata["code_challenge_methods_supported"] == ["S256"]
    assert metadata["registration_endpoint"] == f"{PUBLIC_URL}/register"
    assert metadata["scopes_supported"] == ["full"]


def test_claude_published_identity_starts_sign_in(harness: TestClient) -> None:
    """An authorization request with Claude.ai's client id URL continues to sign-in, not an error."""
    response = harness.get("/authorize", params=_authorize_params(CLAUDE_CALLBACK))

    assert response.status_code == 302
    location = urlparse(response.headers["location"])
    assert f"{location.scheme}://{location.netloc}" == PUBLIC_URL
    assert "error" not in location.query


def test_redirect_missing_from_client_metadata_is_refused(harness: TestClient) -> None:
    """A redirect URI that Claude.ai's metadata document does not list is never redirected to."""
    response = harness.get("/authorize", params=_authorize_params("https://attacker.example/callback"))

    assert response.status_code == 400
    assert "location" not in response.headers
