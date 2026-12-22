# 09 — Provider Integration Design

Status: APPROVED by the operator 2026-12-21. Not built.

## 1. Problem

Each existing downloader reimplements sessions, pacing, retries and manifests. Adding FMP the same way would add a ninth variant, and FMP has traps the probe exposed (silent row caps, no usage headers) that should be handled once.

## 2. Shape

A small provider package with one contract, used by an operator CLI. No service, no daemon.

```mermaid
flowchart LR
  CLI[scripts/backtest/fmp_ingest.py<br/>plan · fetch · validate · promote · snapshot] --> AD
  subgraph PKG[provider package]
    AD[FmpAdapter]
    CAT[endpoint catalog<br/>TOML]
    TR[transport<br/>header auth · no redirects · host pin]
    BUD[budget + usage ledger]
    PG[paging rules]
    CK[checkpoint = request-hash file exists]
    VAL[schema + quality validators]
    MAP[field mapping<br/>provider → canonical]
  end
  AD --> CAT & TR & BUD & PG & CK
  TR --> Q[(quarantine/fmp/…)]
  Q --> VAL --> MAP --> L[(lake/reference, lake/fundamentals, lake_v2/us-fmp-v1)]
  BUD --> U[(governance/providers/fmp-usage.jsonl)]
  VAL --> R[gate report]
```

Location: `services/backtesting/providers/` beside the existing `ingestion.py`, `s3_data_catalog.py` and `data_quality.py`, which it reuses. It is not placed under `qe/`, because the engine and `qe.ai` contain no network code and should stay that way. Final placement is confirmed in the first story's review.

## 3. Contract

Derived from the `SourceConnector` sketch in the North Star document, reduced to what batch reference data needs.

| Method | Responsibility |
|---|---|
| `plan(dataset, scope)` | Expand a dataset and a universe into concrete requests, with an estimate of calls and bytes |
| `fetch(request)` | Perform one request, land the bytes unchanged, write a manifest line. Idempotent |
| `validate(dataset, ingest)` | Schema check and dataset-specific quality checks; produce a gate report |
| `curate(dataset, ingest)` | Map to the canonical model and write curated Parquet to a new build directory |
| `describe()` | Provider id, default trust, auth method, known limits |

The NSE and Zerodha downloaders are not rewritten. They can be wrapped behind the same contract later if there is a reason; there is none today.

## 4. Component rules

| Concern | Rule | Basis |
|---|---|---|
| Authentication | Key from `FMP_PROVIDER_API_KEY` in the environment or `.env`; sent as a header; never logged; scrubbed from any body that echoes it | Probe |
| Host safety | Requests go only to the FMP host; redirects are refused | Probe script |
| Endpoint catalog | One TOML file (`services/backtesting/providers/fmp/catalog.toml`; TOML, not YAML, because the package is standard-library-only and Python reads TOML natively) listing each dataset: path, parameters, paging style, row cap, core fields, markets, expected content type | Row caps differ by endpoint |
| Pacing | Default 5 requests per second, single connection; configurable down. Far below the published 3,000 per minute | No reason to go faster |
| Retry | Up to 3 attempts on timeout or 5xx with exponential backoff and jitter. No retry on 4xx. A 429 stops the job and records it | Plan rules, relaxed slightly for long jobs |
| Paging | Date-windowed for EOD (a response with exactly 5,000 rows means "ask for the earlier window"). Page-numbered for lists. A response that hits a known cap is never accepted as complete. A list may end with an HTTP error instead of an empty page only where the catalog declares that status AND the provider's message for it (`end_of_list_status` + `end_of_list_text`; today only `profile_bulk`: 400, "Invalid or missing query parameter - part"), only after at least one page with rows, and never for 401/402/403/429 | 5,000 and 4,000 caps seen; `profile-bulk` part 4 |
| Checkpointing | A request is identified by a hash of dataset, path and parameters. If its file exists in the current ingest, it is skipped. A stopped job resumes by rerunning the same command | Existing downloader pattern |
| Budget | Per-job caps on calls and bytes, declared in the plan and enforced as hard stops | Probe pattern |
| Usage ledger | Every request appends dataset, bytes on the wire, decoded bytes and timestamp to `governance/providers/fmp-usage.jsonl`. The CLI refuses to start a job whose estimate would take the trailing-30-day total past a configured ceiling (default 50% of 150 GB) | FMP returns no usage headers |
| Schema validation | Required fields present; types parse; unknown new fields are recorded, not fatal; a missing required field is fatal | |
| Error bodies | A 200 response is inspected for an error object before it is accepted | Seen on `financial-reports-json` |
| Empty responses | An empty 200 is recorded as "no data" for that symbol, distinct from failure, and never as coverage | Plan rule |
| Provenance | Each raw file has a manifest line: dataset, parameters without the key, status, sizes, SHA-256, retrieved-at. A refused request records the first 200 bytes of the provider's message (`error_excerpt`) | |
| Verification pulls | `--trial NAME` lands responses under `quarantine/fmp-trials/NAME/`, apart from real ingests, metered in the same ledger, never promotable; `--catalog FILE` names the hypotheses being tried | Story E05-S1 |
| Quality reporting | Each `validate` writes a markdown and JSON report next to the ingest; promotion requires a passing report | Existing `data_quality.to_markdown` |
| Incremental runs | Each dataset declares how it refreshes: by date (`eod-bulk`), by symbol list changed since last run, or by period (statement bulk) | |
| Concurrency | None. One job at a time, guarded by a lock file | Single operator |

## 5. Stages and who runs them

| Stage | Command | Writes | Human gate |
|---|---|---|---|
| Plan | `fmp_ingest.py plan --dataset … --universe …` | Nothing; prints calls, bytes, duration estimates | Operator reads it |
| Fetch | `fmp_ingest.py fetch …` | `quarantine/fmp/…`, usage ledger | — |
| Validate | `fmp_ingest.py validate …` | Gate report | — |
| Promote | `fmp_ingest.py promote …` | New curated build directory | Requires the dataset's registry entry to be approved by a human |
| Snapshot | `fmp_ingest.py snapshot …` | `_snapshots/ds-*.json` via the existing function | — |

## 6. Failure handling

| Failure | Behaviour |
|---|---|
| Network drop mid-job | Retry, then stop. Rerun resumes |
| 429 | Stop immediately, record, do not auto-resume |
| Budget reached | Stop, report what remains |
| Schema drift (required field gone) | Validation fails; nothing is promoted; raw is kept |
| Row cap hit with no further page possible | Dataset marked incomplete in the report |
| Key missing | Exit before any request |
| Lake files evicted from iCloud | Validators that need the lake list the files and stop; they download only with an explicit flag |

## 7. Testing

- A fake transport for unit tests, as in the probe's self-test: paging, caps, retries, budget stops, key scrubbing, error bodies.
- A recorded-response fixture set taken from the probe run for mapping tests.
- A contract test per dataset: raw fixture in, canonical rows out, compared to a checked-in expectation.
- No test calls the real API.

## 8. Alternatives considered

| Alternative | Why not |
|---|---|
| FMP's Python SDKs or community clients | They hide paging and caps, add a dependency, and still need our manifesting |
| One more standalone script | Repeats the pacing, retry and manifest code a ninth time |
| A general ingestion framework (Airbyte, Meltano, Dagster) | A service and a learning curve for one provider and one operator |
| Rewriting existing downloaders onto the contract first | Risk to working ingestion for no data gain |

## 9. Acceptance criteria

- A job interrupted at any point resumes without refetching completed requests.
- A response with exactly the cap's row count triggers a further request or an "incomplete" flag; tested.
- The usage ledger's trailing-30-day total matches the sum of manifest sizes.
- The key appears in no file the package writes; tested with a server that echoes it.
- Promotion is refused when the registry entry is not approved.
