"""Tests for server configuration."""

import pytest

from mcp_zammad.config import TransportConfig, TransportType


def test_transport_config_defaults() -> None:
    """Test default transport configuration."""
    config = TransportConfig()
    assert config.transport == TransportType.STDIO
    assert config.host is None
    assert config.port is None


def test_transport_config_http_from_env(monkeypatch) -> None:
    """Test HTTP transport configuration from environment."""
    monkeypatch.setenv("MCP_TRANSPORT", "http")
    monkeypatch.setenv("MCP_HOST", "0.0.0.0")
    monkeypatch.setenv("MCP_PORT", "8080")

    config = TransportConfig.from_env()
    assert config.transport == TransportType.HTTP
    assert config.host == "0.0.0.0"
    assert config.port == 8080


def test_transport_config_transport_case_insensitive(monkeypatch) -> None:
    """Test MCP_TRANSPORT accepts any case."""
    monkeypatch.setenv("MCP_TRANSPORT", "HTTP")
    monkeypatch.setenv("MCP_PORT", "8080")

    config = TransportConfig.from_env()
    assert config.transport == TransportType.HTTP


def test_transport_config_stdio_from_env(monkeypatch) -> None:
    """Test stdio transport configuration from environment."""
    monkeypatch.setenv("MCP_TRANSPORT", "stdio")

    config = TransportConfig.from_env()
    assert config.transport == TransportType.STDIO
    assert config.host is None
    assert config.port is None


def test_transport_config_invalid_transport(monkeypatch) -> None:
    """Test invalid transport type raises error."""
    monkeypatch.setenv("MCP_TRANSPORT", "invalid")

    with pytest.raises(ValueError, match="Invalid transport type"):
        TransportConfig.from_env()


def test_transport_config_http_requires_port(monkeypatch) -> None:
    """Test HTTP transport requires port."""
    monkeypatch.setenv("MCP_TRANSPORT", "http")
    monkeypatch.delenv("MCP_PORT", raising=False)

    config = TransportConfig.from_env()
    with pytest.raises(ValueError, match="HTTP transport requires MCP_PORT"):
        config.validate()


def test_transport_config_http_defaults_host() -> None:
    """Test HTTP transport defaults to localhost."""
    config = TransportConfig(transport=TransportType.HTTP, port=8000)
    config.validate()
    assert config.host == "127.0.0.1"


def test_transport_config_port_non_numeric(monkeypatch) -> None:
    """Test non-numeric port string raises error."""
    monkeypatch.setenv("MCP_TRANSPORT", "http")
    monkeypatch.setenv("MCP_PORT", "not_a_number")

    with pytest.raises(ValueError, match="MCP_PORT must be a valid integer"):
        TransportConfig.from_env()


@pytest.mark.parametrize("port", [0, 65536, -1])
def test_transport_config_invalid_port(port) -> None:
    """Test invalid port values raise error."""
    config = TransportConfig(transport=TransportType.HTTP, port=port)
    with pytest.raises(ValueError, match="Port must be between 1 and 65535"):
        config.validate()


@pytest.mark.parametrize(
    ("certfile", "keyfile"),
    [("cert.pem", None), (None, "key.pem")],
)
def test_transport_config_ssl_files_must_be_paired(tmp_path, certfile, keyfile) -> None:
    """Setting only one of the SSL files must fail instead of silently serving plain HTTP."""
    config = TransportConfig(
        transport=TransportType.HTTP,
        port=8000,
        ssl_certfile=str(tmp_path / certfile) if certfile else None,
        ssl_keyfile=str(tmp_path / keyfile) if keyfile else None,
    )
    with pytest.raises(ValueError, match="must be set together"):
        config.validate()


def test_transport_config_ssl_file_missing(tmp_path) -> None:
    """A configured SSL file that does not exist fails at validation, not when uvicorn starts."""
    cert = tmp_path / "cert.pem"
    cert.write_text("cert")
    config = TransportConfig(
        transport=TransportType.HTTP,
        port=8000,
        ssl_certfile=str(cert),
        ssl_keyfile=str(tmp_path / "missing.pem"),
    )
    with pytest.raises(ValueError, match="MCP_SSL_KEYFILE must point to a readable file"):
        config.validate()


def test_transport_config_ssl_files_valid(tmp_path) -> None:
    """Readable certificate and key files pass validation and reach the uvicorn config."""
    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    cert.write_text("cert")
    key.write_text("key")
    config = TransportConfig(transport=TransportType.HTTP, port=8000, ssl_certfile=str(cert), ssl_keyfile=str(key))
    config.validate()
    assert config.get_uvicorn_config() == {"ssl_certfile": str(cert), "ssl_keyfile": str(key)}
