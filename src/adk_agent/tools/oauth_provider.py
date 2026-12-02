"""Runtime OAuth token refresh for connectors (ADR-0055, SLICE-354)."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from ..core import (
    AgentRef,
    AuditEvent,
    AuditSink,
    ConnectorSpec,
    CredentialStoreError,
    OAuthTokenBundle,
    Principal,
    ensure_token_url_allowed,
)
from ..metrics import MetricsRegistry
from ..registry.oauth_tokens import OAuthTokenError, OAuthTokenStore
from ..secretstore import SecretNotFound
from ..secretstore.keys import KeyBackendError
from .connectors import ConnectorDenied

logger = logging.getLogger(__name__)

_TOKEN_GRANTS = ("client_credentials", "refresh_token")
_SAFE_METHODS = ("GET", "HEAD")


def _scope_hash(scopes: list[str]) -> str:
    return hashlib.sha256(" ".join(sorted(scopes)).encode("utf-8")).hexdigest()


class OAuthTokenProvider:
    """Acquire and cache an access token for one OAuth connector.

    One provider per connector, shared across all of its operations; refresh is
    single-flight behind an asyncio lock. Token values never enter logs, audits
    or responses.
    """

    def __init__(
        self,
        spec: ConnectorSpec,
        store: OAuthTokenStore,
        secrets: Any,
        *,
        audit: AuditSink | None = None,
        metrics: MetricsRegistry | None = None,
    ) -> None:
        if spec.oauth is None or spec.tenant is None:
            raise ValueError("oauth provider needs a connector with oauth and a tenant")
        self.spec = spec
        self.oauth = spec.oauth
        self.tenant = spec.tenant
        self.store = store
        self.secrets = secrets
        self.audit = audit
        self.metrics = metrics
        self._lock = asyncio.Lock()

    async def access_token(self, *, force: bool = False) -> str:
        bundle: OAuthTokenBundle | None = None
        if not force:
            bundle = await self._load()
            if bundle is not None and not bundle.expired(_now()):
                return bundle.access_token
        async with self._lock:
            if not force:
                bundle = await self._load()
                if bundle is not None and not bundle.expired(_now()):
                    return bundle.access_token
            try:
                bundle = await self._refresh(bundle)
            except (ConnectorDenied, OAuthTokenError, KeyBackendError, CredentialStoreError):
                await self._record("error")
                raise ConnectorDenied("secret_unavailable") from None
            await self._record("ok")
            return bundle.access_token

    async def _load(self) -> OAuthTokenBundle | None:
        try:
            return await self.store.load(self.tenant, self.spec.connector_id)
        except (OAuthTokenError, CredentialStoreError):
            return None

    async def _refresh(self, current: OAuthTokenBundle | None) -> OAuthTokenBundle:
        oauth = self.oauth
        client_id = await self._resolve(oauth.client_id_ref)
        client_secret = await self._resolve(oauth.client_secret_ref)
        data: dict[str, str] = {"client_id": client_id, "client_secret": client_secret}
        if oauth.scopes:
            data["scope"] = " ".join(oauth.scopes)
        if oauth.audience:
            data["audience"] = oauth.audience
        if oauth.grant == "client_credentials":
            data["grant_type"] = "client_credentials"
        else:
            if current is None or not current.refresh_token:
                raise ConnectorDenied("secret_unavailable")
            data["grant_type"] = "refresh_token"
            data["refresh_token"] = current.refresh_token
        payload = await self._exchange(oauth.token_url, data)
        access_token = payload.get("access_token")
        if not isinstance(access_token, str) or not access_token:
            raise ConnectorDenied("secret_unavailable")
        expires_at = None
        expires_in = payload.get("expires_in")
        if isinstance(expires_in, int) and expires_in > 0:
            expires_at = _now() + timedelta(seconds=expires_in)
        refresh_token = payload.get("refresh_token")
        if not isinstance(refresh_token, str) or not refresh_token:
            refresh_token = current.refresh_token if current is not None else None
        scope = _split_scope(payload.get("scope")) or oauth.scopes
        bundle = OAuthTokenBundle(
            access_token=access_token,
            refresh_token=refresh_token,
            token_type=payload.get("token_type") or "Bearer",
            scope=scope,
            expires_at=expires_at,
        )
        await self.store.save(self.tenant, self.spec.connector_id, bundle, created_by="oauth")
        return bundle

    async def _resolve(self, reference: str) -> str:
        try:
            return await self.secrets.resolve(reference)
        except SecretNotFound:
            raise ConnectorDenied("secret_unavailable") from None

    async def _exchange(self, token_url: str, data: dict[str, str]) -> dict[str, Any]:
        try:
            ensure_token_url_allowed(token_url)
        except ValueError:
            raise ConnectorDenied("secret_unavailable") from None
        try:
            async with httpx.AsyncClient(follow_redirects=False, trust_env=False) as client:
                response = await client.post(token_url, data=data, timeout=10.0)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "oauth token exchange failed for %s: %s",
                self.spec.connector_id,
                type(exc).__name__,
            )
            raise ConnectorDenied("secret_unavailable") from None
        if response.status_code >= 300:
            raise ConnectorDenied("secret_unavailable")
        try:
            payload = response.json()
        except ValueError:
            raise ConnectorDenied("secret_unavailable") from None
        return payload if isinstance(payload, dict) else {}

    async def _record(self, outcome: str) -> None:
        if self.metrics is not None:
            self.metrics.inc("adk_connector_token_refresh_total", {"outcome": outcome})
        if self.audit is None:
            return
        oauth = self.spec.oauth
        await self.audit.emit(
            AuditEvent(
                event_id=uuid.uuid4().hex,
                run_id=uuid.uuid4().hex,
                trace_id=uuid.uuid4().hex,
                tenant=self.tenant,
                principal=Principal(
                    tenant=self.tenant,
                    subject="oauth-refresh",
                    kind="service",
                    roles=[],
                ),
                agent_ref=AgentRef(
                    id=f"connector-{self.spec.connector_id}",
                    version="dev",
                    digest=hashlib.sha256(self.spec.connector_id.encode()).hexdigest(),
                ),
                action="connector.token_refreshed",
                target=self.spec.connector_id,
                args_hash=_scope_hash(oauth.scopes if oauth is not None else []),
                status="ok" if outcome == "ok" else "error",
                error_code=None if outcome == "ok" else "secret_unavailable",
                timestamp=_now(),
            )
        )


def _split_scope(value: Any) -> list[str]:
    if isinstance(value, str):
        return [item for item in value.split(" ") if item]
    return []


def _now() -> datetime:
    return datetime.now(timezone.utc)


__all__ = ["OAuthTokenProvider", "_SAFE_METHODS", "_TOKEN_GRANTS"]
