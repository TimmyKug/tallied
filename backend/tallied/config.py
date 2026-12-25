"""Runtime configuration, read from environment variables (prefix TALLIED_) or a .env file.

Secrets can be given as files (`*_FILE` variants) so they work with systemd credentials,
Docker secrets and agenix.
"""

from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _read_secret(path: str | None) -> str | None:
    if not path:
        return None
    return Path(path).read_text().strip() or None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TALLIED_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://tallied@localhost/tallied"
    # Public base URL, used in notification links ("https://money.example.org").
    base_url: str = "http://localhost:8000"
    # Directory with the built frontend (served at /). Empty: API only.
    frontend_dir: str = ""
    # Address under which assistants reach the MCP server from the internet, e.g.
    # "https://mcp.example.org" (they get "/mcp" on it, after the user signed in and approved
    # them). Empty: off. May be base_url itself; on another host, only the few paths
    # assistants need are served there. See docs/mcp.md.
    mcp_public_url: str = ""
    # Send session cookies only over HTTPS. Turn off for plain-HTTP development.
    cookie_secure: bool = True
    session_days: int = 30
    # Allow creating the first user through the API/UI (onboarding). Further users need an
    # admin or `tallied create-user`.
    allow_signup: bool = True

    # Key that encrypts bank credentials at rest (32 bytes, base64). Generate with
    # `tallied gen-key`. Without it, bank connections cannot store a PIN.
    secret_key: str | None = None
    secret_key_file: str | None = None

    # FinTS: product registration number from the Deutsche Kreditwirtschaft. Without it, the
    # FinTS importer is disabled; everything else works.
    # Minimum minutes between unattended syncs of one connection (PSD2: ~4/day).
    fints_sync_interval_minutes: int = 360
    # Enable Banking syncs in the background. Many banks allow only 4 unattended fetches a
    # day per account (a sync fetches balances and transactions), so this is less often.
    open_banking_sync_interval_minutes: int = 720

    # Where exchange rates come from (a Frankfurter server, see tallied/rates.py), for totals
    # across currencies. Only asked if somebody has money in a currency other than their main
    # one, and never told which. Empty: off; other currencies are then left out of totals.
    exchange_rates_url: str = "https://api.frankfurter.dev/v2"

    # Paperless-ngx: show matching documents (invoices, receipts) on a transaction. API base
    # as Tallied reaches it, and optionally the address your browser uses for links.
    paperless_url: str | None = None
    paperless_public_url: str | None = None
    paperless_token: str | None = None
    paperless_token_file: str | None = None

    @property
    def mcp_resource(self) -> str:
        """The MCP server's address, which access tokens are bound to."""
        return f"{self.mcp_public_url}/mcp"

    @model_validator(mode="after")
    def _check_mcp_public_url(self) -> "Settings":
        if not self.mcp_public_url:
            return self
        self.mcp_public_url = self.mcp_public_url.rstrip("/")
        url = urlsplit(self.mcp_public_url)
        if url.path or url.query or url.fragment or "@" in url.netloc:
            raise ValueError("TALLIED_MCP_PUBLIC_URL must be just https://host, without a path")
        for name, value in (("MCP_PUBLIC_URL", url), ("BASE_URL", urlsplit(self.base_url))):
            local = value.hostname in ("localhost", "127.0.0.1", "::1")
            if not value.hostname or not (
                value.scheme == "https" or (value.scheme == "http" and local)
            ):
                raise ValueError(f"TALLIED_{name} must be an https:// address for the MCP login")
        # Clients compare addresses character by character.
        self.mcp_public_url = f"{url.scheme}://{url.netloc.lower()}"
        return self

    @model_validator(mode="after")
    def _load_secret_files(self) -> "Settings":
        if not self.secret_key:
            self.secret_key = _read_secret(self.secret_key_file)
        if not self.paperless_token:
            self.paperless_token = _read_secret(self.paperless_token_file)
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
