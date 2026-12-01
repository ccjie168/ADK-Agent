"""OAuth token bundles for connectors (ADR-0055)."""

from __future__ import annotations

import hashlib
import os
import re
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

_SEGMENT = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


class OAuthTokenBundle(BaseModel):
    """The encrypted payload stored under ``oauth.<connector_id>``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    access_token: str = Field(min_length=1, max_length=8192)
    refresh_token: str | None = Field(default=None, min_length=1, max_length=8192)
    token_type: str = Field(default="Bearer", min_length=1, max_length=32)
    scope: list[str] = Field(default_factory=list)
    expires_at: datetime | None = None

    @field_validator("access_token", "refresh_token", "token_type")
    @classmethod
    def _no_control_characters(cls, value: str | None) -> str | None:
        if value is not None and any(character in value for character in "\r\n"):
            raise ValueError("token values must not contain newlines")
        return value

    @field_validator("scope")
    @classmethod
    def _bounded_scope(cls, values: list[str]) -> list[str]:
        if len(values) > 20:
            raise ValueError("at most 20 scopes")
        for value in values:
            if not value or len(value) > 200:
                raise ValueError("scopes must be 1..200 characters")
        return values

    @field_validator("expires_at")
    @classmethod
    def _timezone_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("expires_at must be timezone-aware")
        return value

    def expired(self, now: datetime, *, skew_seconds: float = 60) -> bool:
        """Missing expiry means no caching: every call refreshes."""
        if self.expires_at is None:
            return True
        return self.expires_at <= now + timedelta(seconds=skew_seconds)


def oauth_aad(connector_id: str) -> bytes:
    """Additional authenticated data binding a bundle to one connector."""
    return f"adk-connector-oauth:{connector_id}".encode()


def oauth_credential_id(connector_id: str) -> str:
    """A credential-store-safe id for the bundle, hashed when the id is not a segment."""
    candidate = f"oauth.{connector_id}"
    if _SEGMENT.fullmatch(candidate):
        return candidate
    digest = hashlib.sha256(connector_id.encode()).hexdigest()[:32]
    return f"oauth.{digest}"


def ensure_token_url_allowed(token_url: str) -> None:
    """Loopback token endpoints are a demo/test exception behind an environment switch."""
    parts = urlsplit(token_url)
    if (
        parts.scheme == "http"
        and parts.hostname in {"127.0.0.1", "localhost", "::1"}
        and os.environ.get("ADK_ALLOW_LOOPBACK_TOKEN_URL") != "1"
    ):
        raise ValueError("loopback token_url needs ADK_ALLOW_LOOPBACK_TOKEN_URL=1")


__all__ = [
    "OAuthTokenBundle",
    "ensure_token_url_allowed",
    "oauth_aad",
    "oauth_credential_id",
]
