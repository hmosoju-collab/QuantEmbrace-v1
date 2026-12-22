"""Provider dataset registry: the human gate in front of the lake (story E09-S5, ADR-046).

A registry is a TOML file under ``governance/providers/`` with one table per provider
dataset. It records what a human has decided about that dataset. Code reads it and
never writes it: approving a dataset means a person edits the file and commits it.

    [datasets.profile]
    trust_state = "PROMOTED"            # QUARANTINED | VALIDATED | PROMOTED | RESEARCH_ONLY | REJECTED
    backtest_eligible = true
    eligibility_note = ""
    gate_report = "quarantine/fmp/dataset=profile/ingest_date=2026-12-21/_gate_report.json"
    gate_report_sha256 = "<64 hex>"
    approved_by = "<a person>"
    approved_on = 2026-12-22

Rules:

    * only ``PROMOTED`` and ``RESEARCH_ONLY`` allow a build; every other state refuses
    * an approval names one gate report by path AND SHA-256, so it covers exactly the
      ingest that report describes — a later ingest needs its own report and approval
    * ``RESEARCH_ONLY`` data can be built but is never backtest-eligible
    * a dataset with no entry, or a missing registry file, is not approved

The endpoint, parameters, paging and row cap of a dataset live in the provider's catalog
and are not repeated here, so the two cannot disagree.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
import re
import tomllib
from typing import Any

from backtesting.providers.base import ProviderConfigError, ProviderError

SCHEMA_VERSION = 1
TRUST_STATES = ("QUARANTINED", "VALIDATED", "PROMOTED", "RESEARCH_ONLY", "REJECTED")
PROMOTABLE_STATES = ("PROMOTED", "RESEARCH_ONLY")
_ALLOWED_KEYS = frozenset({
    "trust_state", "backtest_eligible", "eligibility_note", "gate_report", "gate_report_sha256",
    "approved_by", "approved_on", "refresh", "notes",
})
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
# Not a person. The governance rule is that a human approves (CLAUDE.md); this only
# catches placeholders and obvious automation, it cannot prove who typed the name.
_NOT_A_PERSON = frozenset({
    "", "tbd", "todo", "none", "n/a", "na", "?", "unknown", "auto", "automatic", "automation",
    "bot", "script", "system", "ci", "ai", "llm", "claude", "agent", "assistant",
})


# The approver a dress-rehearsal registry writes (scripts/backtest/fmp_build_all.py, ADR-055). It parses like a
# name so a rehearsal can run end to end in a scratch root, and ``promote`` refuses it unless the caller says,
# explicitly, that this is a rehearsal (and the FMP adapter refuses that for the real data folder).
REHEARSAL_APPROVER = "DRESS REHEARSAL - not an approval"


class RegistryError(ProviderConfigError):
    """The registry file is missing or invalid."""


class PromotionRefused(ProviderError):
    """The gate said no. Nothing was written."""


@dataclass(frozen=True)
class RegistryEntry:
    dataset: str
    trust_state: str = "QUARANTINED"
    backtest_eligible: bool = False
    eligibility_note: str = ""
    gate_report: str = ""
    gate_report_sha256: str = ""
    approved_by: str = ""
    approved_on: date | None = None
    refresh: str = ""
    notes: str = ""

    @property
    def promotable(self) -> bool:
        return self.trust_state in PROMOTABLE_STATES


def _entry(name: str, table: Mapping[str, Any]) -> RegistryEntry:
    def bad(msg: str) -> RegistryError:
        return RegistryError(f"registry dataset {name!r}: {msg}")

    if not isinstance(table, dict):
        raise bad("must be a table")
    unknown = sorted(set(table) - _ALLOWED_KEYS)
    if unknown:
        raise bad(f"unknown keys {unknown}")
    state = table.get("trust_state", "QUARANTINED")
    if state not in TRUST_STATES:
        raise bad(f"trust_state must be one of {TRUST_STATES}")
    eligible = table.get("backtest_eligible", False)
    if not isinstance(eligible, bool):
        raise bad("backtest_eligible must be true or false")
    if eligible and state != "PROMOTED":
        raise bad(f"backtest_eligible = true needs trust_state PROMOTED (it is {state})")
    for key in ("eligibility_note", "gate_report", "gate_report_sha256", "approved_by", "refresh", "notes"):
        if not isinstance(table.get(key, ""), str):
            raise bad(f"{key} must be a string")
    approved_on = table.get("approved_on")
    if approved_on is not None and (not isinstance(approved_on, date) or isinstance(approved_on, datetime)):
        raise bad("approved_on must be a TOML date (YYYY-MM-DD, unquoted)")
    entry = RegistryEntry(
        dataset=name, trust_state=state, backtest_eligible=eligible,
        eligibility_note=table.get("eligibility_note", ""), gate_report=table.get("gate_report", "").strip(),
        gate_report_sha256=table.get("gate_report_sha256", "").strip().lower(),
        approved_by=table.get("approved_by", "").strip(), approved_on=approved_on,
        refresh=table.get("refresh", ""), notes=table.get("notes", ""),
    )
    if entry.promotable:
        if entry.approved_by.lower() in _NOT_A_PERSON:
            raise bad(f"trust_state {state} needs approved_by to name the person who approved it")
        if entry.approved_on is None:
            raise bad(f"trust_state {state} needs approved_on")
        if not entry.gate_report or not _SHA_RE.match(entry.gate_report_sha256):
            raise bad(f"trust_state {state} needs gate_report and its gate_report_sha256 (64 hex characters)")
    if not entry.backtest_eligible and entry.promotable and not entry.eligibility_note.strip():
        raise bad("backtest_eligible = false on a promotable dataset needs eligibility_note saying why")
    return entry


def load_registry(path: Path, *, known_datasets: Collection[str] | None = None) -> dict[str, RegistryEntry]:
    """Parse and validate a registry file. Any defect raises ``RegistryError``.

    ``known_datasets``: the provider's catalog names; an entry for anything else is an error.
    """
    path = Path(path)
    if not path.is_file():
        raise RegistryError(f"no dataset registry at {path}; no dataset is approved")
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise RegistryError(f"cannot read registry {path}: {exc}") from exc
    if raw.get("schema_version") != SCHEMA_VERSION:
        raise RegistryError(f"registry {path}: schema_version must be {SCHEMA_VERSION}")
    extra = sorted(set(raw) - {"schema_version", "provider", "datasets"})
    if extra:
        raise RegistryError(f"registry {path}: unknown top-level keys {extra}")
    datasets = raw.get("datasets", {})
    if not isinstance(datasets, dict):
        raise RegistryError(f"registry {path}: datasets must be tables")
    if known_datasets is not None:
        strangers = sorted(set(datasets) - set(known_datasets))
        if strangers:
            raise RegistryError(f"registry {path}: {strangers} are not datasets in the catalog")
    return {name: _entry(name, table) for name, table in datasets.items()}


def require_promotable(registry: Mapping[str, RegistryEntry], dataset: str) -> RegistryEntry:
    """Return the entry if its state allows a build; else refuse."""
    entry = registry.get(dataset)
    if entry is None:
        raise PromotionRefused(f"dataset {dataset!r} has no registry entry; it is not approved")
    if not entry.promotable:
        raise PromotionRefused(
            f"dataset {dataset!r} is {entry.trust_state} in the registry; only {' or '.join(PROMOTABLE_STATES)} "
            "can be built. A human must review the gate report and approve it there.")
    return entry


def require_approval(registry: Mapping[str, RegistryEntry], dataset: str, *,
                     report_ref: str, report_sha256: str) -> RegistryEntry:
    """Return the entry if a human has approved exactly this gate report; else refuse."""
    entry = require_promotable(registry, dataset)
    if entry.gate_report != report_ref:
        raise PromotionRefused(
            f"dataset {dataset!r} is approved for {entry.gate_report!r}, not for this ingest's report "
            f"{report_ref!r}. Each ingest needs its own approval.")
    if entry.gate_report_sha256 != report_sha256:
        raise PromotionRefused(
            f"dataset {dataset!r}: the gate report on disk is not the one that was approved "
            f"(approved {entry.gate_report_sha256[:12]}…, on disk {report_sha256[:12]}…). "
            "The report was regenerated after approval; it needs to be reviewed and approved again.")
    return entry
