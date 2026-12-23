# Research ↔ Session Calendar ↔ Corrected Lake Integration (2026-10-01)

> Integration and validation only. No LLM client, Anthropic, Bedrock, API key, Zerodha, VIX, news, paper trading, broker, risk or execution. The corrected lake was not rebuilt, calendar `v1` was not changed, and snapshot `ds-55f743b2f32a4243` was not modified.
> Builds on [nse-calendar-implementation-2026.md](nse-calendar-implementation-2026.md) and [nse-trading-calendar-validation.md](nse-trading-calendar-validation.md).

## 1. Old weekday behaviour (replaced)

`check_data_freshness` counted Monday–Friday days in `(actual_data_date, requested_as_of]`. It over-counted exchange holidays (a Friday → Monday request across the confirmed holiday 2026-09-14 reported 1 session of staleness), counted nothing for a special weekend session, and could not tell a settled date from an unknown one. It also never checked that the data's own date was a session.

## 2. New behaviour (session calendar)

`qe/ai/orchestration/graph.py::check_data_freshness(requested, actual, calendar)`:

1. no usable data date → refuse;
2. the data's own date must be a **confirmed session** (`calendar.is_session(actual)`), otherwise refuse (this catches data built without the calendar, such as the original lake's holiday rows);
3. staleness = `calendar.sessions_after(actual, requested)`: confirmed sessions in `(actual, requested]`, strict;
4. more than `MAX_RESEARCH_DATA_STALENESS_TRADING_DAYS` refuses.

**The threshold is unchanged: 5 sessions** (5 allowed, 6 refused). The weekday function `trading_days_behind` no longer exists; there is no weekday fallback anywhere.

| Calendar state | Behaviour |
|---|---|
| Confirmed holiday / weekend | not a session, not counted |
| Confirmed special session | counted (tested with a synthetic calendar; `v1` has none confirmed) |
| UNVERIFIED or UNKNOWN date inside the window | **refuse** ("the calendar cannot settle…") |
| Date outside calendar coverage (e.g. 2026-10-01 against `v1`, which ends 2026-09-30) | **refuse** (needs a later calendar version) |
| Calendar file missing, unreadable, or digest mismatch | **refuse**, before the data is loaded |

Same-day requests (`actual == requested`) report 0 without a range lookup, but the calendar must still load and the data date must be a confirmed session.

## 3. Calendar version

Calendar id `nse-session-v1` (file `governance/calendars/nse-session-v1.json`); its internal version string, used in configs and journals, is **`v1`**. Digest `6c8f9f4e99c6d8e4fc94402011f2fabd7556acc08a10bdea9b0d1731b8ed7989`. Coverage 2019-08-23 → 2026-09-30. The file was not touched (its modification time and digest are unchanged).

## 4. Corrected dataset and snapshot

Configured in the existing research-config mechanism (`ResearchRunConfig`, which has its own hash with `exclude_none`): a new optional `data_source` block, set in `configs/qe_ai_research_anthropic.yaml` and `configs/qe_ai_research_bedrock.yaml`:

```yaml
data_source:
  dataset: nse-cal-v1
  lake_root: backtest-data/lake_v2/nse-cal-v1
  snapshot_id: ds-55f743b2f32a4243
  calendar_version: v1
```

Before every run `verify_pinned_source` (`qe/ai/tools/datasource.py`) checks, read-only: the directory name equals the dataset; the snapshot manifest exists and names that id; its recorded calendar version and digest equal the loaded calendar's; and **every one of the 17,274 files re-hashes** to its manifest entry. The panel is then read from that artifact and `data_snapshot_id` is the pinned id. No snapshot is created in the artifact (the old behaviour of writing a per-run snapshot is used only when no `data_source` is set). Fusion (`run_fusion`) reads the same pinned artifact, so it cannot diverge onto another lake.

The config hash of the fake default config is unchanged (`a2f7b3aae256`, no `data_source`). The two real-backend configs have new hashes (anthropic `a501cf14741d` → `23fda557a65f`, bedrock `4ecd746b72da`); the shadow gate is still an unsigned DRAFT bound to no hash, so nothing was invalidated.

## 5. No-fallback rule

- A pinned source that cannot be verified raises `ResearchRunRefused`, naming `requested_dataset`, `expected_snapshot`, `actual` (for example "missing", the snapshots found on disk, or "N of M files do not verify"), the reason, and "No fallback to the original lake was attempted."
- `backtest-data/lake` is never consulted when a `data_source` is set, even when the pinned artifact fails (tested with a perfectly good decoy "original lake": it is never read, and neither is the pinned lake after verification fails).
- **A real backend (`bedrock`, `anthropic`) without a `data_source` is refused** (`requires a data_source`), so the original lake cannot silently become a paid research source. The fake backend, which tests use, keeps the legacy book-lake path.
- Order inside `run_research`: spend flag → session calendar → pinned source verification → data load → freshness guard → **only then** the LLM client. `--allow-llm-spend` authorizes spending; it bypasses neither the guard nor the pinned-source check (tested).

## 6. Import boundary

The only change to `tests/qe/ai/test_ai_boundary.py` is one line adding **`qe.data.session_calendar`** to `ALLOWED_QE`. `qe.data.snapshot` was already allowed. No other module, no network, no AWS, no engine import was permitted; all 449 passing boundary cases (plus the known iCloud-duplicate failure) confirm nothing else changed.

## 7. Verification evidence

**Real offline dry run** (the committed anthropic config, the real corrected lake, the real calendar; `resolve_research_data` only, no client, no journal; $0):

| | |
|---|---|
| `requested_as_of` | 2026-09-30 |
| `information_cutoff` | 2026-09-30 15:30 IST |
| `actual_price_date` | **2026-09-30** |
| staleness | **0** sessions (maximum 5) |
| calendar | `nse-session-v1`, version `v1`, digest `6c8f9f4e99c6d8e4…` |
| dataset | `nse-cal-v1` (`backtest-data/lake_v2/nse-cal-v1`) |
| snapshot | **`ds-55f743b2f32a4243`**, fully re-verified in about 6 s |
| panel | 495 rows × 3,027 symbols, 2024-09-30 → 2026-09-30; **0 non-session rows** |
| book's own lake (`backtest-data/lake`) | not read |
| VIX | not loaded: `lake_v2` has no INDICES; VIX is untouched |
| negative controls | as_of 2026-10-01 refused (outside coverage); 2026-02-02 vs 2026-01-30 refused (UNVERIFIED weekend in between) |

**Snapshot unchanged:** the manifest's SHA-256 is identical before and after the dry run; the artifact still holds one manifest; no file under `lake_v2` is newer than its build manifest; `journals/ai` still has 6 files (no new journal).

## 8. Tests

| Suite | Result |
|---|---|
| `test_ai_freshness_guard.py` (rewritten for sessions) | **28 passed** |
| `test_ai_pinned_source.py` (new) | **16 passed** |
| `test_session_calendar.py` | 41 passed |
| Orchestration 15, CLI 3, fusion 22 + parity 2, snapshot 8, engine-untouched 5 | all passed |
| Boundary | 449 passed, **1 failed: the known iCloud duplicate `qe/ai/llm/bedrock 2.py`, left as is** |
| Full `tests/qe` | **892 passed, 1 failed (that same case), 0 skipped** |
| ruff | clean |

Covered: fresh 2026-09-30 = 0; confirmed holiday and weekend not counted; confirmed special session counted; UNVERIFIED/UNKNOWN/out-of-coverage refuse; five allowed / six refused; changed calendar digest refused; missing calendar refused with no weekday fallback; `--allow-llm-spend` cannot bypass; pinned-source verification (missing dir, wrong dataset name, unknown snapshot, modified file, missing file, different calendar); no fallback to the book's lake; real backend without `data_source` refused; no snapshot written into the artifact; research and fusion use the same artifact and fusion refuses after tampering; the committed real configs pin `nse-cal-v1` / `ds-55f743b2f32a4243` / `v1`. Mutation checks (skip verification, let the calendar guess, fall back to the book lake on refusal) each break at least one test.

Existing tests keep running without a calendar file through an autouse fixture that supplies a synthetic Mon–Fri calendar **only** when the default version has no file in the test's base_dir; any real, tampered, missing or non-default calendar goes through the real loader.

## 9. Files changed

| File | Change |
|---|---|
| `qe/ai/orchestration/graph.py` | session-calendar freshness guard; calendar load; pinned-source resolution; manifest fields; no weekday counting |
| `qe/ai/tools/datasource.py` (new) | `verify_pinned_source`, `load_calendar_or_refuse`, `DataSourceRefused` |
| `qe/ai/tools/pit.py` | `load_research_data(source=, calendar=)`: read-only pinned branch |
| `qe/ai/config.py` | optional `DataSourceConfig` + `ResearchRunConfig.data_source` |
| `qe/ai/llm/__init__.py` | `require_spend_allowed` (same check, callable before data resolution) |
| `qe/ai/fusion/view.py` | fusion loads the config's pinned artifact |
| `qe/ai/orchestration/__init__.py` | exports `DEFAULT_CALENDAR_VERSION` |
| `configs/qe_ai_research_anthropic.yaml`, `configs/qe_ai_research_bedrock.yaml` | `data_source` block |
| `tests/qe/ai/test_ai_boundary.py` | one allowlist line: `qe.data.session_calendar` |
| `tests/qe/ai/conftest.py` | autouse synthetic-calendar fixture |
| `tests/qe/ai/test_ai_freshness_guard.py` | rewritten for sessions |
| `tests/qe/ai/test_ai_pinned_source.py`, `tests/qe/ai/pinned_world.py` (new) | pinned-source tests and helper |
| `docs/operations/failure-handling.md` | guard section updated |
| `docs/architecture/research-calendar-integration-2026.md` | this document |

## 10. Files and data deliberately untouched

`backtest-data/lake_v2/nse-cal-v1` (including `ds-55f743b2f32a4243`), `governance/calendars/nse-session-v1.json`, the original lake `backtest-data/lake`, raw Bhavcopy and manifests, all older snapshots, the pre-refresh archive, `qe/data/*`, `scripts/backtest/*`, `qe/engine/*`, `qe/risk.py`, `qe/execution.py`, `qe/live_gate.py`, `qe/killswitch.py`, `qe/config.py`, `qe/research/*`, `services/*`, the paper books, `configs/qe_ai_shadow_gate.yaml`, `tests/qe/ai/test_ai_engine_untouched.py`, VIX and news data, and the iCloud duplicate `qe/ai/llm/bedrock 2.py`.

## 11. Remaining items (state only)

- `run_shadow` and `post_trade` still load through the book's own lake path (not on the research run path); they are unchanged and not pinned.
- Calendar `v1` ends 2026-09-30: any `as_of` after it, and 2026-02-01 / the UNVERIFIED special sessions, refuse until a later calendar version settles them.
- The pinned lake has no INDICES, so VIX evidence is unavailable until it is refreshed separately.
- The staleness message prints `calendar_version=v1`; the calendar id `nse-session-v1` is in its filename and this document.
