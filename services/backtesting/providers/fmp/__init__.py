"""FMP (Financial Modeling Prep) provider (ADR-044…053).

What exists: the pinned host, the credential name, a transport factory and
``describe()`` (E09-S1); the endpoint catalog ``catalog.toml`` (E09-S2); the usage
ledger location and bandwidth ceiling (E09-S3); ``plan`` and a resumable ``fetch``
into the quarantine landing area (E09-S4); ``validate`` (gate report), ``promote``
(human-gated build into the lake) and ``snapshot`` (E09-S5).

FMP data is LOW trust until a dataset is promoted (ADR-046): everything ``fetch``
writes lands under ``backtest-data/quarantine/fmp/`` and nowhere else. The only way
from there into a lake root is ``promote``, which refuses unless a person has approved
that ingest's gate report in ``governance/providers/fmp-datasets.toml``. Curators are
registered in ``fmp/curators.py``; a dataset without one is refused even when approved.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import asdict
from datetime import UTC, date, datetime
from pathlib import Path
import re
import time
from typing import Any

from backtesting.providers.base import PlanEstimate, ProviderConfigError, ProviderInfo
from backtesting.providers.catalog import CatalogError, DatasetSpec, load_catalog
from backtesting.providers.credentials import Redactor, load_secret
from backtesting.providers.fmp.checks import DATASET_CHECKS
from backtesting.providers.fmp.curators import (  # noqa: F401  (CURATORS re-exported)
    CURATORS,
    LakeCurators,
)
from backtesting.providers.ingest import (
    LOCK_NAME,
    IngestJob,
    expand_scopes,
    job_lock,
    make_plan,
)
from backtesting.providers.promote import (
    Curator,
    list_builds,
    promote,
    snapshot_build,
    write_curated,
)
from backtesting.providers.registry import PromotionRefused, RegistryEntry, load_registry
from backtesting.providers.transport import HttpTransport
from backtesting.providers.usage import GB, JobBudget, MeteredFetcher, UsageLedger
from backtesting.providers.validate import IngestView, validate_ingest

PROVIDER_ID = "fmp"
KEY_NAME = "FMP_PROVIDER_API_KEY"
HOST = "financialmodelingprep.com"
BASE_URL = f"https://{HOST}/stable/"
AUTH_FIELD = "apikey"
CATALOG_PATH = Path(__file__).with_name("catalog.toml")
_REPO = Path(__file__).resolve().parents[4]
USAGE_LEDGER_PATH = _REPO / "governance" / "providers" / "fmp-usage.jsonl"
REGISTRY_PATH = _REPO / "governance" / "providers" / "fmp-datasets.toml"
DATA_ROOT = _REPO / "backtest-data"
LANDING_REL = "quarantine/fmp"  # how curated rows and the registry refer to the landing area
LANDING_ROOT = DATA_ROOT / LANDING_REL
# Verification pulls (parameter discovery, depth checks) land here, apart from real ingests.
TRIALS_REL = "quarantine/fmp-trials"
_TRIAL_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_INGEST_DIR_RE = re.compile(r"^ingest_date=(\d{4}-\d{2}-\d{2})$")
# Published allowance (docs/fmp/04 §1, not verified by us): 150 GB per trailing 30 days.
BANDWIDTH_ALLOWANCE_BYTES = 150 * GB
BANDWIDTH_WINDOW_DAYS = 30
# Self-imposed ceiling (docs/fmp/10 §1): half the allowance, counted on decoded bytes.
DEFAULT_CEILING_BYTES = BANDWIDTH_ALLOWANCE_BYTES // 2
DEFAULT_PACE_S = 0.2  # 5 requests per second (docs/fmp/09 §4); published limit is 50 per second


_INDIAN_SUFFIXES = (".NS", ".BO")


def check_symbol_markets(spec: DatasetSpec, items: list[dict[str, Any]]) -> None:
    """Refuse a plan that would put a symbol in a dataset declared for another market.

    A dataset declared only for India takes ``.NS``/``.BO`` symbols; one declared only for the US
    takes none of them. US and Indian data are separate datasets so that each is approved on its
    own gate report (ADR-046). GLOBAL and mixed datasets are not checked.
    """
    markets = set(spec.markets)
    if markets not in ({"IN"}, {"US"}):
        return
    want_indian = markets == {"IN"}
    wrong = sorted({str(i["symbol"]) for i in items if "symbol" in i
                    and str(i["symbol"]).upper().endswith(_INDIAN_SUFFIXES) != want_indian})
    if wrong:
        market = "India (.NS/.BO symbols)" if want_indian else "the US (no .NS/.BO symbols)"
        raise ProviderConfigError(f"dataset {spec.name!r} is for {market}; {len(wrong)} symbol(s) do not fit, "
                                  f"e.g. {wrong[:5]}. Use the dataset for their market.")


def load_key(env_path: Path | None = None) -> str:
    return load_secret(KEY_NAME, env_path)


def load_fmp_catalog() -> dict[str, DatasetSpec]:
    """The FMP endpoint catalog (datasets, paging styles, known row caps). Story E09-S2."""
    return load_catalog(CATALOG_PATH)


def usage_ledger(path: Path | None = None) -> UsageLedger:
    """The FMP usage ledger (append-only). Story E09-S3."""
    return UsageLedger(path or USAGE_LEDGER_PATH, provider=PROVIDER_ID, window_days=BANDWIDTH_WINDOW_DAYS)


def make_transport(secret: str, *, auth: str = "header", timeout_s: float = 45.0) -> HttpTransport:
    return HttpTransport(
        host=HOST, base_url=BASE_URL, secret=secret, auth=auth, auth_name=AUTH_FIELD, timeout_s=timeout_s
    )


class _Paced:
    """Spaces requests at least ``interval_s`` apart. Single-threaded by design."""

    def __init__(self, transport: Any, interval_s: float, sleep: Callable[[float], None]):
        self._transport, self._interval, self._sleep, self._last = transport, interval_s, sleep, 0.0

    def get(self, path: str, params: Mapping[str, Any], cap: int) -> Any:
        wait = self._interval - (time.monotonic() - self._last)
        if wait > 0:
            self._sleep(wait)
        try:
            return self._transport.get(path, params, cap)
        finally:
            self._last = time.monotonic()


class FmpAdapter:
    """Implements ``ProviderAdapter`` for FMP.

    ``plan`` needs nothing but the catalog. ``fetch`` needs a credential, which is read
    only when a fetch actually starts (after the pre-flight and the lock), unless a
    transport is injected (tests).
    """

    def __init__(
        self,
        *,
        landing_root: Path | None = None,
        ledger_path: Path | None = None,
        ceiling_bytes: int = DEFAULT_CEILING_BYTES,
        env_path: Path | None = None,
        transport: Any = None,
        secret_for_redaction: str | None = None,
        pace_s: float = DEFAULT_PACE_S,
        sleep: Callable[[float], None] = time.sleep,
        data_root: Path | None = None,
        registry_path: Path | None = None,
        curators: Mapping[str, Curator] | None = None,
        catalog_path: Path | None = None,
        landing_rel: str = LANDING_REL,
        lock_path: Path | None = None,
        job_prefix: str = "",
        allow_rehearsal: bool = False,
    ):
        self.landing_root = Path(landing_root) if landing_root else LANDING_ROOT
        self.landing_rel = landing_rel.strip("/")
        self._lock_path = Path(lock_path) if lock_path else None  # default: one lock per landing root
        self._job_prefix = job_prefix  # tells a trial's ledger lines from a real job's
        self._allow_rehearsal = allow_rehearsal  # dress rehearsals only (fmp_build_all.py), never the real folder
        self._catalog_path = Path(catalog_path) if catalog_path else CATALOG_PATH
        # A redirected landing root (tests) never falls back to the real lake or registry.
        redirected = landing_root is not None
        self.data_root = Path(data_root) if data_root else (None if redirected else DATA_ROOT)
        self.registry_path = Path(registry_path) if registry_path else (None if redirected else REGISTRY_PATH)
        self.curators: Mapping[str, Curator] = (LakeCurators(self.data_root) if curators is None
                                                else curators)
        self.ledger = usage_ledger(ledger_path)
        self.ceiling_bytes = ceiling_bytes
        self._env_path = env_path if env_path is not None else _REPO / ".env"
        self._transport = transport
        self._secret = secret_for_redaction
        self._pace_s = pace_s
        self._sleep = sleep
        self._catalog: dict[str, DatasetSpec] | None = None

    def describe(self) -> ProviderInfo:
        return ProviderInfo(
            provider_id=PROVIDER_ID,
            display_name="Financial Modeling Prep (stable API)",
            host=HOST,
            auth=f"header:{AUTH_FIELD}",
            default_trust="LOW",
            limits={
                # Published figures, not verified by us (docs/fmp/04 §1).
                "published_calls_per_minute": 3000,
                "published_bandwidth_gb_trailing_30d": 150,
                # Observed in the 2026-12-21 probe (docs/fmp/05 §6).
                "observed_row_caps": {"historical-price-eod": 5000, "dividends-calendar": 4000},
                "usage_headers": False,
            },
        )

    # -- catalog -------------------------------------------------------------------
    def catalog(self) -> dict[str, DatasetSpec]:
        if self._catalog is None:
            self._catalog = load_catalog(self._catalog_path)
        return self._catalog

    def spec(self, dataset: str) -> DatasetSpec:
        try:
            return self.catalog()[dataset]
        except KeyError:
            raise CatalogError(f"unknown FMP dataset {dataset!r}; see the catalog") from None

    def ingest_dir(self, dataset: str, ingest_date: date) -> Path:
        self.spec(dataset)
        return self.landing_root / f"dataset={dataset}" / f"ingest_date={ingest_date.isoformat()}"

    # -- contract ------------------------------------------------------------------
    def plan(self, dataset: str, scope: Mapping[str, Any]) -> PlanEstimate:
        """``scope``: ``{"sets": {key: [values…]}}`` (cross product) or ``{"items": [scope dicts]}``;
        optional ``max_calls`` / ``max_decoded_bytes`` override the default caps."""
        spec = self.spec(dataset)
        if "items" in scope:
            items = [dict(i) for i in scope["items"]]
        else:
            items = expand_scopes(spec, scope.get("sets", {}))
        check_symbol_markets(spec, items)
        return make_plan(spec, items, max_calls=scope.get("max_calls"),
                         max_decoded_bytes=scope.get("max_decoded_bytes"))

    def fetch(self, plan: PlanEstimate, ingest_dir: Path) -> dict[str, Any]:
        """Pre-flight against the ceiling, take the lock, then run the job. Resumable."""
        spec = self.spec(plan.dataset)
        ingest_dir = Path(ingest_dir)
        try:
            ingest_date = date.fromisoformat(ingest_dir.name.removeprefix("ingest_date="))
        except ValueError:
            raise ProviderConfigError(f"not an ingest directory: {ingest_dir}") from None
        if ingest_dir.parent.name != f"dataset={plan.dataset}":
            raise ProviderConfigError(f"{ingest_dir} is not a directory for dataset {plan.dataset!r}")
        landing_root = ingest_dir.parent.parent

        preflight = self.ledger.preflight(plan.est_decoded_bytes, ceiling_bytes=self.ceiling_bytes)
        job_id = f"{self._job_prefix}{plan.dataset}@{ingest_date.isoformat()}"
        with job_lock(self._lock_path or landing_root / LOCK_NAME, job_id):
            transport, secret = self._transport, self._secret
            if transport is None:
                secret = load_key(self._env_path)
                transport = make_transport(secret)
            if not secret:
                raise ProviderConfigError("an injected transport needs secret_for_redaction")
            budget = JobBudget(plan.max_calls, plan.max_decoded_bytes)
            fetcher = MeteredFetcher(
                _Paced(transport, max(self._pace_s, spec.min_interval_s), self._sleep),
                budget=budget, ledger=self.ledger, job_id=job_id, sleep=self._sleep,
            )
            job = IngestJob(spec, ingest_dir, fetcher, Redactor(secret), ingest_date=ingest_date)
            summary = job.run(plan.scopes)
        out = asdict(summary)
        out["ok"] = summary.ok
        out["ingest_dir"] = str(ingest_dir)
        out["plan"] = {"est_calls": plan.est_calls, "est_decoded_bytes": plan.est_decoded_bytes,
                       "max_calls": plan.max_calls, "max_decoded_bytes": plan.max_decoded_bytes}
        out["budget_used"] = {"calls": budget.calls, "decoded_bytes": budget.decoded_bytes,
                              "wire_bytes": budget.wire_bytes}
        out["trailing_decoded_bytes_before"] = preflight.trailing.decoded_bytes
        return out

    # -- validate / promote / snapshot (E09-S5) -------------------------------------
    def ingest_ref(self, ingest_dir: Path) -> str:
        """How an ingest is named in reports, the registry and curated rows (never an absolute path)."""
        ingest_dir = Path(ingest_dir)
        return f"{self.landing_rel}/{ingest_dir.parent.name}/{ingest_dir.name}"

    def ingest_dates(self, dataset: str) -> list[date]:
        self.spec(dataset)
        root = self.landing_root / f"dataset={dataset}"
        found = [_INGEST_DIR_RE.match(p.name) for p in root.iterdir()] if root.is_dir() else []
        return sorted(date.fromisoformat(m.group(1)) for m in found if m)

    def latest_ingest_dir(self, dataset: str) -> Path:
        dates = self.ingest_dates(dataset)
        if not dates:
            raise ProviderConfigError(f"nothing has been fetched for dataset {dataset!r} "
                                      f"(no ingest under {self.landing_root})")
        return self.ingest_dir(dataset, dates[-1])

    def validate(self, dataset: str, ingest_dir: Path) -> dict[str, Any]:
        """Check a landed ingest and write its gate report. No network, no credential."""
        spec = self.spec(dataset)
        return validate_ingest(spec, Path(ingest_dir), provider=PROVIDER_ID, ingest_ref=self.ingest_ref(ingest_dir),
                               extra_checks=DATASET_CHECKS.get(dataset, ()))

    def _curator(self, dataset: str) -> Curator:
        self.spec(dataset)
        curator = self.curators.get(dataset)
        if curator is None:
            raise PromotionRefused(f"no curator is registered for dataset {dataset!r}: its mapping to the "
                                   "canonical model has not been built yet. Nothing was written.")
        return curator

    def _require_roots(self) -> tuple[Path, Path]:
        if self.data_root is None or self.registry_path is None:
            raise ProviderConfigError("data_root and registry_path must be given when landing_root is redirected")
        return self.data_root, self.registry_path

    def curate(self, dataset: str, ingest_dir: Path, out_dir: Path) -> list[Path]:
        """Map an ingest to curated Parquet in a NEW directory outside the lake (inspection only).

        This is not promotion and applies no gate, so it refuses any directory inside a lake root.
        """
        spec, curator = self.spec(dataset), self._curator(dataset)
        out_dir = Path(out_dir).resolve()
        guarded = [self.data_root] if self.data_root else []
        if DATA_ROOT not in guarded:
            guarded.append(DATA_ROOT)
        for root in guarded:
            for lake in ("lake", "lake_v2", "lake_archive"):
                if out_dir.is_relative_to((root / lake).resolve()):
                    raise PromotionRefused(f"{out_dir} is inside a lake root; curated data enters the lake "
                                           "only through promote")
        view = IngestView(spec, Path(ingest_dir), ingest_ref=self.ingest_ref(ingest_dir))
        files = write_curated(curator, view, out_dir, provider=PROVIDER_ID)
        return [out_dir / f["path"] for f in files]

    def registry(self) -> dict[str, RegistryEntry]:
        _, registry_path = self._require_roots()
        return load_registry(registry_path, known_datasets=set(self.catalog()))

    def promote(self, dataset: str, ingest_dir: Path) -> dict[str, Any]:
        """Human-gated build of a validated ingest into the lake. Refuses with nothing written
        unless the registry approves this ingest's gate report."""
        data_root, registry_path = self._require_roots()
        self._guard_real_folder(data_root, registry_path)
        return promote(provider=PROVIDER_ID, spec=self.spec(dataset), ingest_dir=Path(ingest_dir),
                       ingest_ref=self.ingest_ref(ingest_dir), data_root=data_root,
                       registry_path=registry_path, curators=self.curators, known_datasets=self.catalog(),
                       allow_rehearsal=self._allow_rehearsal)

    def _guard_real_folder(self, data_root: Path, registry_path: Path) -> None:
        """The repository's data folder is promoted into only under the repository's registry, and never
        by a rehearsal adapter (ADR-055)."""
        real = DATA_ROOT.resolve()
        resolved = Path(data_root).resolve()
        if resolved == real or resolved.is_relative_to(real):
            if Path(registry_path).resolve() != REGISTRY_PATH.resolve():
                raise PromotionRefused(f"{data_root} is the repository's data folder; it is promoted into only "
                                       f"under {REGISTRY_PATH}, not {registry_path}. Nothing was written.")
            if self._allow_rehearsal:
                raise PromotionRefused("a dress-rehearsal adapter never promotes into the repository's data "
                                       "folder. Nothing was written.")

    def builds(self, dataset: str) -> list[dict[str, Any]]:
        data_root, _ = self._require_roots()
        return list_builds(data_root, self._curator(dataset))

    def snapshot(self, dataset: str, build_id: str | None = None) -> dict[str, Any]:
        """Pin a promoted build with ``qe.data.snapshot.create_snapshot``."""
        data_root, _ = self._require_roots()
        return snapshot_build(data_root=data_root, curator=self._curator(dataset), build_id=build_id)


def trial_adapter(name: str, *, catalog_path: Path | None = None, **kwargs: Any) -> FmpAdapter:
    """An adapter for a verification pull: it lands under ``quarantine/fmp-trials/<name>/``,
    is metered in the same usage ledger (job ids prefixed ``trial:<name>:``), holds the same lock as
    real jobs, may use its own catalog of hypotheses, and can never promote (it has no lake
    root and no registry)."""
    if not _TRIAL_NAME_RE.match(name):
        raise ProviderConfigError(f"trial name {name!r} must be letters, digits, '.', '_' or '-'")
    rel = f"{TRIALS_REL}/{name}"
    # Same lock as real jobs: one key, one job at a time, whatever the landing area.
    return FmpAdapter(landing_root=DATA_ROOT / rel, landing_rel=rel, catalog_path=catalog_path,
                      lock_path=DATA_ROOT / LANDING_REL / LOCK_NAME, job_prefix=f"trial:{name}:", **kwargs)


def today_utc() -> date:
    return datetime.now(UTC).date()
