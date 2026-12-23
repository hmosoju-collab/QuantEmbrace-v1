"""Credential loading and redaction. A secret's value never leaves this module in text form."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from backtesting.providers.base import ProviderConfigError

REDACTED = "<REDACTED>"


def load_secret(name: str, env_path: Path | None = None, *, min_length: int = 8) -> str:
    """Read ``name`` from the environment, else from a dotenv-style file.

    Accepts ``NAME=value``, ``export NAME=value`` and quoted values. Raises
    ``ProviderConfigError`` naming the variable (never its value) when it is
    missing or implausibly short.
    """
    value = os.environ.get(name, "")
    if not value and env_path is not None and env_path.exists():
        for raw in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if line.startswith("export "):
                line = line[len("export ") :].lstrip()
            if line.startswith(f"{name}="):
                value = line.split("=", 1)[1].strip().strip("'\"")
                break
    if len(value) < min_length:
        where = f"environment or {env_path.name}" if env_path is not None else "environment"
        raise ProviderConfigError(f"{name} is not set ({where}). Nothing was sent.")
    return value


class Redactor:
    """Removes one secret from text and bytes before they are printed or written."""

    def __init__(self, secret: str):
        if not secret:
            raise ProviderConfigError("refusing to build a Redactor for an empty secret")
        self._secret = secret

    def __call__(self, text: Any) -> str:
        return str(text).replace(self._secret, REDACTED)

    def scrub(self, data: bytes) -> tuple[bytes, bool]:
        """Bodies are kept verbatim unless the server echoed the secret (e.g. in an error)."""
        needle = self._secret.encode()
        if needle not in data:
            return data, False
        return data.replace(needle, REDACTED.encode()), True

    def __repr__(self) -> str:  # never show the secret in a traceback or debugger
        return "Redactor(<secret>)"
