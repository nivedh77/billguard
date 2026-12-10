"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _load_dotenv_if_present() -> None:
    """Load key=value pairs from a local .env file without overriding process env."""
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv_if_present()


@dataclass(frozen=True)
class Settings:
    """Runtime settings for BillGuard."""

    gemini_api_key: str
    gemini_model: str
    max_upload_bytes: int
    rounding_tolerance: str


def get_settings() -> Settings:
    """Return current runtime settings from environment."""
    api_key = (
        os.environ.get("GEMINI_API_KEY")
        or os.environ.get("GOOGLE_API_KEY")
        or ""
    ).strip()
    model = os.environ.get("GEMINI_MODEL", "gemini-flash-lite-latest").strip() or "gemini-flash-lite-latest"
    try:
        max_mb = int(os.environ.get("MAX_UPLOAD_MB", "10"))
    except ValueError:
        max_mb = 10
    max_mb = max(1, min(max_mb, 25))
    return Settings(
        gemini_api_key=api_key,
        gemini_model=model,
        max_upload_bytes=max_mb * 1024 * 1024,
        rounding_tolerance="0.02",
    )
