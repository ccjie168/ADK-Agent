"""Agent registry: immutable manifests pinned by digest."""

from __future__ import annotations

from ..core import (
    ConnectorConflict,
    ConnectorForbidden,
    ConnectorNotFound,
    GrantRequestConflict,
    GrantRequestError,
    GrantRequestExpired,
    GrantRequestNotFound,
    GrantStoreError,
    GrantStoreUnavailable,
)
from .artifacts import ArtifactStoreError, FileArtifactStore, artifact_digest
from .client import (
    HttpAgentLifecycleStore,
    HttpAgentRegistry,
    HttpEvalReportStore,
    RegistryForbidden,
    RegistryRejected,
    RegistryServiceUnavailable,
)
from .connector_health import ConnectorHealth, check_connector
from .connector_requests import FileConnectorRequestStore
from .connector_requests_postgres import PostgresConnectorRequestStore
from .connectors import FileConnectorStore
from .connectors_client import HttpConnectorStore
from .connectors_postgres import PostgresConnectorStore
from .credentials import FileCredentialStore, credential_is_bound
from .credentials_postgres import PostgresCredentialStore
from .feedback import FileFeedbackStore
from .file import FileAgentRegistry, RegistryConflict, RegistryError, RegistryIntegrityError
from .lifecycle import FileAgentLifecycleStore
from .lifecycle_postgres import PostgresAgentLifecycleStore
from .loader import (
    ArtifactLoadError,
    InProcessArtifactLoader,
    load_agent,
    load_sandbox_agent,
    verify_published_artifact,
)
from .manifest import load_manifest, published_from
from .market import (
    LoadedMarketPackage,
    MarketTrust,
    load_market_package,
    verify_market_package,
)
from .model_provider_keys import FileModelProviderKeyStore
from .model_providers import FileModelProviderStore
from .oauth_tokens import OAuthTokenError, OAuthTokenStore
from .packaging import (
    PackagingError,
    pack_agent,
    pack_files,
    read_artifact_manifest,
    read_artifact_zip,
)
from .paths import UnsafePath, safe_join
from .peer_grants import FilePeerGrantStore
from .peer_grants_postgres import PostgresPeerGrantStore
from .peers import FilePeerStore
from .peers_postgres import PostgresPeerStore
from .postgres import PostgresAgentRegistry, RegistryStoreUnavailable
from .refs import RefError, load_registry_agents, parse_agent_ref
from .releases import FileReleaseStore, PostgresReleaseStore
from .remote_agents import FileRemoteAgentStore, fetch_agent_card
from .remote_agents_postgres import PostgresRemoteAgentStore
from .reports import EvalReportConflict, FileEvalReportStore
from .reports_postgres import PostgresEvalReportStore
from .roles import FileRoleStore
from .roles_postgres import PostgresRoleStore
from .scenarios import (
    FileScenarioStore,
    ScenarioConflict,
    ScenarioStoreError,
    ScenarioStoreUnavailable,
)
from .signing import PublishUnavailable, load_private_key, sign_digest, verify_digest
from .tasks import FileTaskStore
from .terminology import FileConceptSchemeStore
from .terminology_postgres import PostgresConceptSchemeStore
from .tool_grants import FileToolGrantStore
from .tool_grants_postgres import PostgresToolGrantStore
from .trigger_runs import FileTriggerFireStore
from .trigger_runs_postgres import PostgresTriggerFireStore
from .triggers import FileTriggerStore
from .triggers_postgres import PostgresTriggerStore
from .trust import ArtifactTrustError, TrustStore
from .user_bindings import FileUserBindingStore
from .user_bindings_postgres import PostgresUserBindingStore

__all__ = [
    "FileFeedbackStore",
    "FileTaskStore",
    "ArtifactLoadError",
    "ArtifactStoreError",
    "ArtifactTrustError",
    "EvalReportConflict",
    "ConnectorConflict",
    "ConnectorForbidden",
    "ConnectorHealth",
    "ConnectorNotFound",
    "FileAgentLifecycleStore",
    "FileConnectorRequestStore",
    "FileConnectorStore",
    "FileReleaseStore",
    "FileScenarioStore",
    "LoadedMarketPackage",
    "MarketTrust",
    "load_market_package",
    "verify_market_package",
    "ScenarioConflict",
    "ScenarioStoreError",
    "ScenarioStoreUnavailable",
    "FileCredentialStore",
    "OAuthTokenError",
    "OAuthTokenStore",
    "FileModelProviderKeyStore",
    "FileModelProviderStore",
    "FileConceptSchemeStore",
    "FileArtifactStore",
    "FilePeerGrantStore",
    "FilePeerStore",
    "FileRemoteAgentStore",
    "FileRoleStore",
    "FileToolGrantStore",
    "FileTriggerFireStore",
    "FileTriggerStore",
    "FileUserBindingStore",
    "GrantRequestConflict",
    "GrantRequestError",
    "GrantRequestExpired",
    "GrantRequestNotFound",
    "GrantStoreError",
    "GrantStoreUnavailable",
    "InProcessArtifactLoader",
    "PackagingError",
    "PostgresAgentLifecycleStore",
    "PostgresAgentRegistry",
    "PostgresConnectorRequestStore",
    "PostgresConnectorStore",
    "PostgresReleaseStore",
    "PostgresCredentialStore",
    "PostgresConceptSchemeStore",
    "PostgresEvalReportStore",
    "PostgresPeerGrantStore",
    "PostgresPeerStore",
    "PostgresRemoteAgentStore",
    "PostgresRoleStore",
    "PostgresToolGrantStore",
    "PostgresTriggerFireStore",
    "PostgresTriggerStore",
    "PostgresUserBindingStore",
    "PublishUnavailable",
    "FileAgentRegistry",
    "FileEvalReportStore",
    "HttpAgentLifecycleStore",
    "HttpAgentRegistry",
    "HttpConnectorStore",
    "HttpEvalReportStore",
    "RefError",
    "RegistryConflict",
    "RegistryError",
    "RegistryForbidden",
    "RegistryIntegrityError",
    "RegistryRejected",
    "RegistryServiceUnavailable",
    "RegistryStoreUnavailable",
    "TrustStore",
    "UnsafePath",
    "artifact_digest",
    "check_connector",
    "credential_is_bound",
    "fetch_agent_card",
    "load_agent",
    "load_sandbox_agent",
    "verify_published_artifact",
    "load_manifest",
    "load_private_key",
    "load_registry_agents",
    "pack_agent",
    "pack_files",
    "parse_agent_ref",
    "published_from",
    "read_artifact_manifest",
    "read_artifact_zip",
    "safe_join",
    "sign_digest",
    "verify_digest",
]
