"""Provider integration layer for the research data lake (ADR-048).

One contract for batch data providers (``base.ProviderAdapter``) plus the shared
plumbing every provider needs: credential loading and redaction
(``credentials``), a pinned-host HTTP transport with retry (``transport``), a
declared endpoint catalog (``catalog``) and a paging layer that never accepts a
response at a known row cap as complete (``paging``), and per-job budgets with
an append-only usage ledger (``usage``), a resumable ingest job (``ingest``), a
validator that writes a gate report (``validate``), a human-edited dataset registry
(``registry``) and the gated build into the lake (``promote``).

Scope and rules (docs/fmp/09-provider-integration-design.md):
    * research plane only — no broker, no paper/live state, no AWS
    * standard library only, so operator scripts run on a bare interpreter
      (``promote`` imports pyarrow and ``qe.data.snapshot`` lazily, only when it writes)
    * nothing reaches a lake root except through ``promote``, which refuses unless a
      person has approved that ingest's gate report in the registry
    * a secret is never printed, logged or written; it is scrubbed from any
      response body that echoes it
    * requests go to one pinned host; redirects are refused
    * this package is never imported by ``qe`` or ``qe.ai`` (they hold no network code)

Existing per-source downloaders in ``scripts/backtest/`` are not migrated here.
"""

from __future__ import annotations

__all__ = ["base", "catalog", "credentials", "ingest", "paging", "promote", "registry", "transport", "usage", "validate"]
