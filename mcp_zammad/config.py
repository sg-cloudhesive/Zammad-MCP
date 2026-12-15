"""Configuration for MCP server transport."""

from __future__ import annotations

import os
from dataclasses import dataclass
from enum import Enum

# Port validation constants
MIN_PORT = 1
MAX_PORT = 65535


class TransportType(str, Enum):
    """Supported transport types."""

    STDIO = "stdio"
    HTTP = "http"


@dataclass
class TransportConfig:
    """Configuration for MCP transport layer.

    Attributes:
        transport: Transport type (stdio or http)
        host: Host address for HTTP transport (default: 127.0.0.1)
        port: Port number for HTTP transport (required for HTTP)
        ssl_certfile: Path to SSL certificate file (enables HTTPS)
        ssl_keyfile: Path to SSL private key file (required with ssl_certfile)
    """

    transport: TransportType = TransportType.STDIO
    host: str | None = None
    port: int | None = None
    ssl_certfile: str | None = None
    ssl_keyfile: str | None = None

    @classmethod
    def from_env(cls) -> TransportConfig:
        """Create configuration from environment variables.

        Environment Variables:
            MCP_TRANSPORT: Transport type (stdio or http, default: stdio)
            MCP_HOST: Host address for HTTP (default: 127.0.0.1)
            MCP_PORT: Port number for HTTP (required if transport=http)
            MCP_SSL_CERTFILE: Path to SSL certificate (enables HTTPS)
            MCP_SSL_KEYFILE: Path to SSL private key

        Returns:
            TransportConfig instance

        Raises:
            ValueError: If transport type is invalid
        """
        transport_str = os.getenv("MCP_TRANSPORT", "stdio").lower()

        try:
            transport = TransportType(transport_str)
        except ValueError:
            raise ValueError(
                f"Invalid transport type: {transport_str}. Must be one of: {', '.join(t.value for t in TransportType)}"
            ) from None

        host = os.getenv("MCP_HOST")
        port_str = os.getenv("MCP_PORT")
        port = None
        if port_str:
            try:
                port = int(port_str)
            except ValueError:
                raise ValueError(f"MCP_PORT must be a valid integer, got: {port_str}") from None

        return cls(
            transport=transport,
            host=host,
            port=port,
            ssl_certfile=os.getenv("MCP_SSL_CERTFILE"),
            ssl_keyfile=os.getenv("MCP_SSL_KEYFILE"),
        )

    def validate(self) -> None:
        """Validate configuration.

        Raises:
            ValueError: If configuration is invalid
        """
        if self.transport == TransportType.HTTP:
            if self.port is None:
                raise ValueError("HTTP transport requires MCP_PORT environment variable")

            # Validate port range
            if not (MIN_PORT <= self.port <= MAX_PORT):
                raise ValueError(f"Port must be between {MIN_PORT} and {MAX_PORT}, got: {self.port}")

            # Default host to localhost for HTTP if not specified
            if self.host is None:
                self.host = "127.0.0.1"

            self._validate_ssl_files()

    def _validate_ssl_files(self) -> None:
        """Require the SSL certificate and key together, and check both are readable files."""
        if bool(self.ssl_certfile) != bool(self.ssl_keyfile):
            raise ValueError(
                "MCP_SSL_CERTFILE and MCP_SSL_KEYFILE must be set together; "
                "set both to enable HTTPS, or neither to serve plain HTTP."
            )
        for var, path in (("MCP_SSL_CERTFILE", self.ssl_certfile), ("MCP_SSL_KEYFILE", self.ssl_keyfile)):
            if path and not (os.path.isfile(path) and os.access(path, os.R_OK)):
                raise ValueError(f"{var} must point to a readable file, got: {path}")

    def get_uvicorn_config(self) -> dict[str, object] | None:
        """Build uvicorn extras (SSL settings) for ``mcp.run()``, or None if empty."""
        config: dict[str, object] = {}
        if self.ssl_certfile:
            config["ssl_certfile"] = self.ssl_certfile
        if self.ssl_keyfile:
            config["ssl_keyfile"] = self.ssl_keyfile
        return config or None
