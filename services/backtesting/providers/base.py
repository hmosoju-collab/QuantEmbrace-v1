"""The provider contract: plan → fetch → validate → curate (ADR-048).

Kept deliberately small. A provider turns a dataset name and a scope into
concrete requests (``plan``), lands each response unchanged (``fetch``), checks
what landed (``validate``) and maps it to the canonical model (``curate``).
Promotion into the lake is a separate, human-gated step and is not part of this
contract.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
from typing import Any, Protocol, runtime_checkable


class ProviderError(RuntimeError):
    """Base class for provider-layer failures."""


class ProviderConfigError(ProviderError):
    """Bad or missing configuration (credential, host, base URL). Nothing was sent."""


class ProviderStop(ProviderError):
    """A guardrail was hit (rate limit, budget, host pin). The job must stop and report."""


@dataclass(frozen=True)
class ProviderInfo:
    provider_id: str
    display_name: str
    host: str
    auth: str  # how the credential is sent, e.g. "header:apikey"
    default_trust: str = "LOW"  # unknown/unvalidated sources are LOW (data-lake contract §2)
    limits: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class FetchRequest:
    """One GET. ``params`` never contains a credential."""

    dataset: str
    path: str
    params: Mapping[str, Any] = field(default_factory=dict)
    cap_bytes: int = 25 * 1024 * 1024

    def request_hash(self) -> str:
        """Stable identity of the request (dataset + path + params). Used for checkpointing."""
        canonical = json.dumps(
            {"dataset": self.dataset, "path": self.path, "params": dict(self.params)},
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class PlanEstimate:
    """A dataset expanded over a scope, with estimates and the job's hard caps.

    ``est_*`` are estimates. ``max_*`` are the per-job caps the fetch will enforce;
    they are part of the plan so the operator sees them before anything is sent.
    """

    dataset: str
    scopes: tuple[Mapping[str, Any], ...]
    est_calls: int
    est_decoded_bytes: int
    max_calls: int
    max_decoded_bytes: int
    notes: tuple[str, ...] = ()


@runtime_checkable
class ProviderAdapter(Protocol):
    def describe(self) -> ProviderInfo: ...

    def plan(self, dataset: str, scope: Mapping[str, Any]) -> PlanEstimate:
        """Expand a dataset and a scope into a plan. Makes no network call, reads no credential."""
        ...

    def fetch(self, plan: PlanEstimate, ingest_dir: Path) -> dict[str, Any]:
        """Run the planned job into ``ingest_dir``: land every response unchanged with a manifest
        line. Resumable — a request already on disk is never sent again. Returns the job summary."""
        ...

    def validate(self, dataset: str, ingest_dir: Path) -> dict[str, Any]:
        """Schema and quality checks over a landed ingest. Returns the gate report."""
        ...

    def curate(self, dataset: str, ingest_dir: Path, out_dir: Path) -> list[Path]:
        """Map landed responses to the canonical model; write to a NEW build directory."""
        ...
