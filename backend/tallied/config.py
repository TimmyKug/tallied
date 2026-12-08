"""Runtime configuration, read from environment variables (prefix TALLIED_) or a .env file.

Secrets can be given as files (`*_FILE` variants) so they work with systemd credentials,
Docker secrets and agenix.
"""

from functools import lru_cache
from pathlib import Path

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
    fints_product_id: str | None = None
    fints_product_id_file: str | None = None
    # Minimum minutes between unattended syncs of one connection (PSD2: ~4/day).
    fints_sync_interval_minutes: int = 360

    # Paperless-ngx: show matching documents (invoices, receipts) on a transaction. API base
    # as Tallied reaches it, and optionally the address your browser uses for links.
    paperless_url: str | None = None
    paperless_public_url: str | None = None
    paperless_token: str | None = None
    paperless_token_file: str | None = None

    # Trusted reverse-proxy header carrying the user's email (e.g. Tailscale-User-Login).
    # Only set this when the app is reachable exclusively through that proxy.
    trusted_user_header: str | None = None

    @model_validator(mode="after")
    def _load_secret_files(self) -> "Settings":
        if not self.secret_key:
            self.secret_key = _read_secret(self.secret_key_file)
        if not self.fints_product_id:
            self.fints_product_id = _read_secret(self.fints_product_id_file)
        if not self.paperless_token:
            self.paperless_token = _read_secret(self.paperless_token_file)
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
