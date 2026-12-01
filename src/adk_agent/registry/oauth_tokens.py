"""Encrypted OAuth token bundles for connectors (ADR-0055)."""

from __future__ import annotations

from datetime import datetime, timezone

from pydantic import ValidationError

from ..core import (
    CredentialBinding,
    CredentialStore,
    OAuthTokenBundle,
    oauth_aad,
    oauth_credential_id,
)
from ..secretstore.keys import KeyBackend, KeyBackendError


class OAuthTokenError(Exception):
    """A stored token bundle is missing, undecryptable or malformed."""


class OAuthTokenStore:
    """Read and write one encrypted bundle per connector in the credential store."""

    def __init__(self, credentials: CredentialStore, backend: KeyBackend) -> None:
        self.credentials = credentials
        self.backend = backend

    @staticmethod
    def credential_id(connector_id: str) -> str:
        return oauth_credential_id(connector_id)

    async def load(self, tenant: str, connector_id: str) -> OAuthTokenBundle | None:
        binding = await self.credentials.get(tenant, self.credential_id(connector_id))
        if binding is None:
            return None
        if not binding.enabled:
            raise OAuthTokenError("token bundle is disabled")
        if not binding.wrapped_secret or not binding.secret_key_id:
            raise OAuthTokenError("token bundle has no ciphertext")
        try:
            raw = self.backend.unwrap(binding.wrapped_secret, oauth_aad(connector_id))
        except KeyBackendError:
            raise OAuthTokenError("token bundle cannot be decrypted") from None
        try:
            return OAuthTokenBundle.model_validate_json(raw)
        except ValidationError:
            # The cause carries the raw payload; never chain it into logs.
            raise OAuthTokenError("token bundle is invalid") from None

    async def save(
        self,
        tenant: str,
        connector_id: str,
        bundle: OAuthTokenBundle,
        *,
        created_by: str,
    ) -> OAuthTokenBundle:
        credential_id = self.credential_id(connector_id)
        wrapped = self.backend.wrap(
            bundle.model_dump_json().encode("utf-8"), oauth_aad(connector_id)
        )
        key_id = self.backend.current_key_id()
        existing = await self.credentials.get(tenant, credential_id)
        if existing is None:
            await self.credentials.add(
                CredentialBinding(
                    credential_id=credential_id,
                    tenant=tenant,
                    secret_ref=f"secret://{tenant}/{credential_id}",
                    description="connector oauth token bundle",
                    created_by=created_by,
                    created_at=datetime.now(timezone.utc),
                    wrapped_secret=wrapped,
                    secret_key_id=key_id,
                    secret_version=1,
                )
            )
        else:
            await self.credentials.replace_wrapped(tenant, credential_id, wrapped, key_id)
        return bundle


__all__ = ["OAuthTokenError", "OAuthTokenStore"]
