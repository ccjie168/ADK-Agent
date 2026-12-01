"""OAuth token bundles for connectors (ADR-0055)."""

from __future__ import annotations

from datetime import datetime, timedelta

from pydantic import BaseModel, ConfigDict, Field, field_validator


class OAuthTokenBundle(BaseModel):
    """The encrypted payload stored under ``oauth.<connector_id>``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    access_token: str = Field(min_length=1, max_length=8192)
    refresh_token: str | None = Field(default=None, min_length=1, max_length=8192)
    token_type: str = Field(default="Bearer", min_length=1, max_length=32)
    scope: list[str] = Field(default_factory=list)
    expires_at: datetime | None = None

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


__all__ = ["OAuthTokenBundle", "oauth_aad"]
