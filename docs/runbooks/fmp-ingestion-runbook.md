# FMP Ingestion — Operator Runbook

Last updated: 2026-12-22

Status: `plan`, `fetch`, `validate`, `registry`, `usage` and `refresh-plan` (section 10) work today, and so does the offline backup (`fmp_backup.py`, section 11). `promote` builds only a dataset a person has approved in the registry and that has a curator; run `registry` to see which datasets are approved and which have one. A one-command build-all and preview is `[PLANNED — not yet implemented]` (section 12).

## 1. Purpose and scope

> **How to pull FMP (Financial Modeling Prep) data into quarantine, check it, have a person approve it, and build it into the lake.**
> Research data only. Nothing here places a trade, talks to a broker, or changes paper or live behaviour.
> FMP data is LOW trust until a person approves the dataset and it is promoted (ADR-046). NSE Bhavcopy and Zerodha stay the primary sources for India.

Not covered here: the read-only API probe (`scripts/backtest/probe_fmp_api.py`), the existing NSE, Zerodha and US downloaders, and any `qe` run.

Terms used below:

- **Dataset**: one FMP endpoint as the catalog names it (`profile_bulk`, `eod_full`, `income_statement`, …).
- **Scope item**: one combination of the values a dataset is fetched for, for example one symbol, or one symbol and one period. A dataset with no scope has exactly one scope item.
- **Ingest**: one dataset fetched on one UTC date. It is one directory, `dataset=<name>/ingest_date=<YYYY-MM-DD>/`.
- **Gate report**: what `validate` writes about one ingest (`_gate_report.json` and `_gate_report.md`).
- **Curator**: the code that maps one landed dataset to one lake table (`services/backtesting/providers/fmp/curators.py`). A dataset without a curator cannot be promoted.
- **Build**: one `build=<id>/` directory of curated Parquet written by `promote`. A build is never modified after it is written.

## 2. Before you start

Run every command from the repository root.

**The key.** Only `fetch` reads it, and only after the plan is printed, the ceiling is checked and the lock is taken. It must be in the environment variable `FMP_PROVIDER_API_KEY`, or in `.env` at the repository root as a line `FMP_PROVIDER_API_KEY=<value>` (a leading `export ` and quotes are accepted). The environment variable wins over `.env`. Never print the key: no `cat .env`, no `echo $FMP_PROVIDER_API_KEY`. Do not type it on a command line either, because it would stay in the shell history. To check that it is present without showing it:

```bash
grep -cE '^(export )?FMP_PROVIDER_API_KEY=' .env                              # prints a count (want 1), never the value
[ -n "$FMP_PROVIDER_API_KEY" ] && echo "set in environment" || echo "not in environment"
```

**Two interpreters.**

| Commands | Interpreter | Why |
|---|---|---|
| `datasets`, `plan`, `fetch`, `validate`, `registry`, `usage`, `refresh-plan`; `fmp_backup.py`; instrument master `report` | `python3` | Standard library only (Python 3.11 or later) |
| `promote`, `snapshot`; instrument master `build`, `snapshot` | `~/.pyenv/versions/3.11.8/bin/python` | `promote` and `build` need pyarrow; `snapshot` needs `qe` |

**Where things land.** Everything under `backtest-data/` is gitignored; FMP data is never committed (ADR-053).

| What | Path | In git |
|---|---|---|
| Raw responses of a real ingest | `backtest-data/quarantine/fmp/dataset=<name>/ingest_date=<YYYY-MM-DD>/` | No |
| Verification pulls (`--trial NAME`) | `backtest-data/quarantine/fmp-trials/NAME/dataset=<name>/ingest_date=<YYYY-MM-DD>/` | No |
| Job lock, present only while a fetch runs | `backtest-data/quarantine/fmp/.ingest.lock` | No |
| Usage ledger | `governance/providers/fmp-usage.jsonl` | Yes; commit after every job |
| Registry of human approvals | `governance/providers/fmp-datasets.toml` | Yes; commit every change |
| Curated build (after `promote`) | `backtest-data/<lake root>/<table>/build=<id>/`; for `profile_bulk`, `backtest-data/lake/reference/fmp_profiles/build=<id>/` | No |
| Snapshot (after `snapshot`) | `backtest-data/<lake root>/_snapshots/ds-<id>.json` | No |

An ingest directory holds `responses/<request hash>.json.gz` (or `.csv.gz`), `_manifest.jsonl` (one line per request sent), `_runs.jsonl` (one line per run), `_summary.json` (the latest run) and, after `validate`, the two gate report files.

**Current usage.** No network, no key:

```bash
python3 scripts/backtest/fmp_ingest.py usage
```

Read the `Ceiling` line (`0.21% of 75.00 GB used … 74.85 GB remaining` on 2026-12-21). Section 6 explains the numbers.

**The lake is iCloud-synced.** macOS can evict file contents from local disk, and a command that opens an evicted file hangs at about 0% CPU with no output. `fetch` (when resuming), `validate`, `promote`, `snapshot` and the instrument-master commands check first (story E17-S3): if a file they need is evicted they stop with `REFUSED: N of M file(s) are iCloud-evicted …` and the list, having read nothing. Rerun with `--hydrate` to download exactly those files first (one `brctl download` per file) and continue. `--hydrate` applies to that one command only. The probe's `probe` command is not covered; see "A command hangs" in section 7.

## 3. The normal sequence

The whole sequence for one dataset, using `profile_bulk` (global company profiles, no scope) fetched on 2026-12-21:

```bash
python3 scripts/backtest/fmp_ingest.py datasets
python3 scripts/backtest/fmp_ingest.py plan     --dataset profile_bulk
python3 scripts/backtest/fmp_ingest.py fetch    --dataset profile_bulk --yes
python3 scripts/backtest/fmp_ingest.py validate --dataset profile_bulk --ingest-date 2026-12-21
#   a person reads _gate_report.md, then edits governance/providers/fmp-datasets.toml
python3 scripts/backtest/fmp_ingest.py registry
~/.pyenv/versions/3.11.8/bin/python scripts/backtest/fmp_ingest.py promote  --dataset profile_bulk --ingest-date 2026-12-21
~/.pyenv/versions/3.11.8/bin/python scripts/backtest/fmp_ingest.py snapshot --dataset profile_bulk
```

| Exit code | Meaning |
|---|---|
| 0 | Done: plan printed, fetch complete, validate PASS, promoted, snapshotted, usage reported |
| 1 | Refused or bad input. The output says why, usually on a line starting `REFUSED` or `Not started`. Nothing was sent or written |
| 2 | Fetch stopped or incomplete (rerun to resume), or validate FAIL. Also a mistyped command: the argument parser prints `usage: … error: …` |

Fetch a wave only after its plan has been approved (`docs/fmp/10-fmp-ingestion-strategy.md`). Each wave ends with gate reports and stops for approval.

### Step 1 — `datasets`: find the dataset and its scope

```bash
python3 scripts/backtest/fmp_ingest.py datasets
```

It writes nothing. It prints one row per dataset: paging style, row cap, the scope keys you must supply, markets and endpoint path. Use the `scope` column in step 2. A `-` means the dataset takes no scope.

**US and Indian datasets are separate.** Statements, splits and dividends exist twice: `income_statement`, `balance_sheet_statement`, `cash_flow_statement`, `splits`, `dividends` (markets `US`) and their India twins `income_statement_in`, `balance_sheet_statement_in`, `cash_flow_statement_in`, `splits_in`, `dividends_in` (markets `IN`). They call the same FMP endpoints. They are separate datasets because the registry approves one dataset at a time (ADR-046): Indian statements are research-only (FMP has no publication dates for them), and Indian corporate actions are gated by a reconciliation against our detector ledger. `earnings`, `financial_statement_full_as_reported` and the price datasets have no India twin.

**The market guard.** `plan` and `fetch` refuse a symbol whose market does not match the dataset: a dataset for `IN` takes only `.NS`/`.BO` symbols, a dataset for `US` takes none of them. GLOBAL and mixed datasets (`profile`, `eod_full`, the calendars, the bulk files) are not checked. The refusal names the dataset and up to five symbols:

```
REFUSED: dataset 'splits' is for the US (no .NS/.BO symbols); 2 symbol(s) do not fit, e.g. ['INFY.NS', 'RELIANCE.NS']. Use the dataset for their market.
```

Nothing was sent. Split the symbol list by market and use `splits_in` for the Indian ones.

### Step 2 — `plan`: see what a job would cost

```bash
python3 scripts/backtest/fmp_ingest.py plan --dataset profile_bulk
```

It writes nothing and reads no key. Output of 2026-12-21, after Wave 1 had already been fetched (hence `Already there 4`):

```
Dataset        profile_bulk  ->  profile-bulk   (paging: page, row cap: None)
Scope items    1   e.g. {}
Estimate       4 calls, 120.0 MB decoded   [ESTIMATE]
               estimate = 1 scope item(s) x 4 request(s) x 30000000 bytes
               paged (page): the real request count depends on the responses
Hard caps      10 calls, 180.0 MB decoded (the job stops at either)
Usage          trailing 30 days: 154.3 MB decoded in 506 calls (from our ledger)
After this job 274.3 MB projected, ceiling 75.00 GB
Lands in       …/backtest-data/quarantine/fmp/dataset=profile_bulk/ingest_date=2026-12-21
Already there  4 response(s) on disk (a rerun does not request these again)

PLAN ONLY — no request was made and no key was read.
```

Check four things: the scope item count is what you meant, the estimate is the size you expected (section 6 has reference sizes), `After this job` is under the ceiling, and `Lands in` shows the dataset and date you intend.

Scope and limits are set with these flags. `plan` and `fetch` take the same ones, so build the command with `plan` and then change the word to `fetch`.

| Flag | Use |
|---|---|
| `--symbols A,B` or `--symbols-file FILE` | Values for the `symbol` scope key. The file has one symbol per line; lines starting with `#` are ignored. Indian symbols carry FMP's suffix: `RELIANCE.NS` (NSE), `RELIANCE.BO` (BSE) |
| `--set key=v1,v2` (repeatable) | Values for any other scope key (`period`, `exchange`, `isin`, `date`, `year`, `from`, `to`). Several keys make a cross product: one scope item per combination |
| `--max-calls N`, `--max-mb M` | Override the job's hard caps (default 1.5 times the estimate, at least 10 calls and 1 MB) |
| `--ingest-date YYYY-MM-DD` | Use an earlier day's ingest directory (resuming, section 4). The default is today in UTC |
| `--ceiling-gb G` | Override the trailing-usage ceiling for this one command (section 6) |

```bash
python3 scripts/backtest/fmp_ingest.py plan --dataset eod_full --symbols RELIANCE.NS,INFY.NS
python3 scripts/backtest/fmp_ingest.py plan --dataset income_statement --symbols AAPL,MSFT --set period=annual,quarter   # 4 scope items
python3 scripts/backtest/fmp_ingest.py plan --dataset dividends_calendar --set from=2026-11-01 --set to=2026-11-15      # one window
```

For the daily-price datasets (`eod_full`, `eod_non_split_adjusted`, `eod_dividend_adjusted`) FMP returns at most 5,000 rows per call. The job pages backwards automatically until it reaches 1950-01-01 or the date given with `--set from=…`; the estimate assumes three calls per symbol. For the calendar datasets, `from` and `to` are scope keys: give one value each, because two values each would make four windows.

If it did not work: `REFUSED: … scope values are required for ['symbol']` or `unknown scope keys` means the flags do not match the `scope` column of step 1. `REFUSED        the estimate would take usage past the ceiling` (exit 1) is covered in section 7.

### Step 3 — `fetch`: land the raw responses

```bash
python3 scripts/backtest/fmp_ingest.py fetch --dataset profile_bulk --yes
```

Without `--yes` it prints the plan, says `Not started`, and exits 1 without reading the key. With `--yes` it sends requests one at a time, at most five per second. A network error or HTTP 5xx is retried up to three attempts; a 4xx is never retried.

It writes the ingest directory (table in section 2) and one line per request sent in `governance/providers/fmp-usage.jsonl`. Responses are stored unchanged and gzip-compressed; the only edit ever made is scrubbing the key if the server echoes it. It writes nothing outside quarantine and the ledger.

It worked if the exit code is 0, there is no `STOPPED` line and no `INCOMPLETE` line, and the summary line reads `Scope items    N complete (M of them empty), 0 incomplete, 0 not run`. A run that replayed nothing from disk also prints `Plan accuracy  actual / estimate = …`; outside the 1.5x band is not a failure, but note the reason before the next plan relies on that estimate. Scope items counted as `empty` returned HTTP 200 with no rows: that is recorded as "no data", never as coverage, so check that the empty ones are symbols you expected to be empty.

Known behaviour that is normal:

- `profile_bulk` ends with an HTTP 400 on the part after the last one. The catalog declares this status and FMP's message ("Invalid or missing query parameter - part") as the end of the list, so the job completes with exit 0. A 400 with any other message, or on the first part, is still a failure. On 2026-12-21 that was five requests (parts 0 to 3 and the 400); `usage` will show the 400 under `Responses`.
- `delisted_companies` is about 175 pages of 100 rows.
- A rerun of a finished job sends nothing, except that `profile_bulk` asks for the part after the last one again (one call, 54 bytes).

If it did not work: exit 2 with `STOPPED` or `INCOMPLETE` lines. Do not validate yet. Find the reason in section 7, then resume as in section 4.

### Step 4 — `validate`: write the gate report

```bash
python3 scripts/backtest/fmp_ingest.py validate --dataset profile_bulk --ingest-date 2026-12-21
```

No network, no key. Without `--ingest-date` it takes the latest ingest of the dataset; pass the date so there is no doubt which one you validated. It writes `_gate_report.json` and `_gate_report.md` into the ingest directory and changes no raw file. Validating an unchanged ingest again reproduces the same bytes and the same SHA-256.

It worked if it prints `Verdict        PASS`, exits 0, and prints the two registry lines for step 6:

```
Report SHA-256 <64 hex characters>

A PASS promotes nothing. To approve this ingest, a person reviews the report and sets, in governance/providers/fmp-datasets.toml:
    gate_report = "quarantine/fmp/dataset=profile_bulk/ingest_date=2026-12-21/_gate_report.json"
    gate_report_sha256 = "<64 hex characters>"
    plus trust_state, approved_by and approved_on.
```

If it prints `Verdict        FAIL` (exit 2), each `ERROR` line names the check that failed. Section 7 lists them. A FAIL can never be promoted.

### Step 5 — a person reviews the gate report

Open `_gate_report.md` in the ingest directory. Check that:

- the response, row and scope item counts are what you expected (Wave 1 `profile_bulk` on 2026-12-21: 96,779 rows in four parts);
- no scope item is incomplete, and any "no data" items are expected;
- you have read every `WARN` finding (for example empty required fields, no-data scope items, bars with open or close outside the high-low range) and accept it;
- the `INFO` list of undeclared fields and the date range look like the dataset you asked for.

What PASS means: what landed is intact, complete, and shaped as the catalog declares. What it does not mean: that FMP's values are correct. Cross-checks against our primary sources are separate work (`docs/fmp/05-fmp-api-verification-results.md`). A PASS promotes nothing.

### Step 6 — a person approves in the registry

Approval is a person editing `governance/providers/fmp-datasets.toml` and committing it. No command, script or assistant writes that file. Add one table for the dataset, or edit the table it already has (a second table with the same name makes the file unreadable):

```toml
[datasets.profile_bulk]
trust_state = "PROMOTED"              # or "RESEARCH_ONLY": buildable, never backtest-eligible
backtest_eligible = true              # true is allowed only with PROMOTED
eligibility_note = ""                 # required when a promotable dataset has backtest_eligible = false
gate_report = "quarantine/fmp/dataset=profile_bulk/ingest_date=2026-12-21/_gate_report.json"
gate_report_sha256 = "<the 64 hex characters validate printed>"
approved_by = "<your name>"           # a person; placeholders such as tbd, auto, bot, ai, claude, agent are rejected
approved_on = 2026-12-22              # unquoted date
```

`gate_report` is the path of the report relative to `backtest-data/`, and `gate_report_sha256` is the SHA-256 of that file. `validate` prints both, ready to paste. The hash is also in `_gate_report.md`, and `shasum -a 256 <ingest directory>/_gate_report.json` gives the same value. `refresh` and `notes` are optional free text; any other key is rejected.

The approval covers one ingest only: the one that report describes. A later ingest of the same dataset needs its own report and a new approval. After approving, leave that ingest directory alone. A rerun that lands nothing new reproduces the same report and keeps the approval valid; a rerun that adds or replaces responses produces a different report, and its different SHA-256 voids the approval.

Check that the file parses, then commit it. The commit is the record of who approved what.

```bash
python3 scripts/backtest/fmp_ingest.py registry
git add governance/providers/fmp-datasets.toml      # then commit, once the registry row is right
```

It worked if the dataset's row shows the state, `yes` or `no` under `eligible`, your name and the date. If the entry is malformed it prints `REFUSED: registry dataset '…': <what is wrong>` (exit 1), and `registry` and `promote` refuse for every dataset until the file is fixed. The `curator` column shows `yes` for a dataset that has a curator.

### Step 7 — `promote`: build into the lake

`promote` builds a dataset only when both hold: a person has approved that ingest in the registry, and the dataset has a curator. Run `registry` first: its `trust_state` column shows the approval and its `curator` column shows `yes` for a dataset that has one. On 2026-12-22 `profile_bulk` was the only dataset approved (`PROMOTED`, its 2026-12-21 ingest) and the only one with a curator (story E12-S1; it builds `lake/reference/fmp_profiles`). Any other dataset stops at `has no registry entry`, `is QUARANTINED in the registry` or `no curator is registered` until its approval and its curator exist.

```bash
~/.pyenv/versions/3.11.8/bin/python scripts/backtest/fmp_ingest.py promote --dataset profile_bulk --ingest-date 2026-12-21
```

Pass `--ingest-date`: the default is the latest ingest, which may not be the approved one. Before writing anything it checks, in this order: the registry entry is `PROMOTED` or `RESEARCH_ONLY`; a gate report exists; the registry names that report by path and SHA-256; the report is for this dataset and ingest and its verdict is PASS; the ingest on disk is unchanged since validation; a curator exists; every curated row fits the curator's schema; pyarrow is available.

It writes one new directory, `backtest-data/<lake root>/<table>/build=<id>/`, holding the Parquet files and `_build.json`. For `profile_bulk` that is `backtest-data/lake/reference/fmp_profiles/build=<id>/` with `part-0.parquet`. It modifies or removes no existing lake file and no raw file. It never edits the registry.

It worked if it exits 0 and prints `Build`, `Table`, `Rows`, `Approved by` and `Directory`. Promoting the same ingest again finds the build and prints `already existed — nothing was written`. If it prints `REFUSED: …` (exit 1), nothing was written; section 7 lists every refusal.

### Step 8 — `snapshot`: pin the build

```bash
~/.pyenv/versions/3.11.8/bin/python scripts/backtest/fmp_ingest.py snapshot --dataset profile_bulk
```

Add `--build <id>` when the table has more than one build (the refusal lists the ids). It hashes the build's files and writes `backtest-data/<lake root>/_snapshots/ds-<id>.json`, using the same mechanism as every other lake snapshot (`qe.data.snapshot`). It worked if it prints `Snapshot       ds-…  (N files)` and exits 0. Snapshotting the same build again gives the same id and rewrites nothing.

## 4. Resuming and re-running

**A stopped job.** Rerun the same `fetch` command. A response already on disk is never requested again, so only what is missing is sent. Failed requests are not kept and are requested again. Each run starts with the full per-job caps; responses replayed from disk do not count against them or appear in the ledger. A job that stopped on its budget cap is resumed the same way.

**A new day.** The ingest date is the UTC date, not your local date. If the UTC date has changed since the job started, add `--ingest-date <the original date>`; the fetch output prints the exact flag in its last line (`Not complete. To resume, rerun the same command with --ingest-date …`). Without it, the command starts a new ingest directory from zero and spends the bandwidth again. To see which dates exist: `ls backtest-data/quarantine/fmp/dataset=<name>/`.

**After an HTTP 429.** Do not rerun at once and never from a loop or a script, whatever the last output line says. See section 7.

**After resuming.** Run `validate` again. If the ingest changed, the report and its SHA-256 change, and an approval must cite the new one.

**A stale lock file.** `fetch` refuses with `another ingest job holds …/.ingest.lock (job '…', pid N, <state>)`. The state is `running`, `NOT running (stale lock)` or `unknown`. A fetch removes its lock when it ends, including on Ctrl-C and on errors; a lock is left behind only when the process was killed outright or the machine went down. Confirm that no job is running, then remove the file by hand. Nothing removes it automatically.

```bash
cat backtest-data/quarantine/fmp/.ingest.lock        # {"pid": …, "job_id": "…", "started_utc": "…"}
ps -p <pid> -o pid=,command=                          # is that pid alive, and is it fmp_ingest.py? (a pid can be reused)
pgrep -fl fmp_ingest.py                               # is any fetch running at all?
rm backtest-data/quarantine/fmp/.ingest.lock          # only when both show no fetch
```

A trial takes the same lock as a real job (`backtest-data/quarantine/fmp/.ingest.lock`), so only one fetch of either kind runs at a time. In the ledger a trial's job id starts with `trial:NAME:`, so `usage` shows trial and real calls apart.

## 5. Verification pulls: `--trial` and `--catalog`

Use a trial when you are finding something out and do not yet trust the catalog entry: whether an endpoint honours a parameter, how far back its history goes, what window size stays under a row cap. A request that fails for good, or comes back at a row cap, stays in the manifest of the ingest it was sent in, and that ingest keeps failing validation; a trial keeps such requests out of real ingests.

```bash
python3 scripts/backtest/fmp_ingest.py plan     --dataset profile --symbols AAPL --trial depth-check
python3 scripts/backtest/fmp_ingest.py fetch    --dataset profile --symbols AAPL --trial depth-check --yes
python3 scripts/backtest/fmp_ingest.py validate --dataset profile --trial depth-check
```

- `--trial NAME` is accepted by `plan`, `fetch` and `validate`. NAME is letters, digits, `.`, `_` or `-`, starting with a letter or digit, at most 64 characters. The output starts with a `TRIAL` line.
- Responses land under `backtest-data/quarantine/fmp-trials/NAME/`, apart from real ingests. They can never be promoted: `promote` and `snapshot` have no `--trial` flag.
- A trial is metered in the same usage ledger and checked against the same ceiling.
- `--catalog FILE` names a catalog of the hypotheses being tried, in the same TOML format as the real catalog. It is accepted only together with `--trial`; real ingests always use the built-in catalog. Example: `docs/fmp/evidence/E05-S1-trials.toml`, used with `--trial E05-S1`.

Where the evidence goes, following story E05-S1: keep the trial catalog and the computed results under `docs/fmp/evidence/`, and record the outcome in `docs/fmp/05-fmp-api-verification-results.md`. A fact that held is then written into the `evidence` field of the real catalog entry, as a reviewed change.

## 6. Budgets and usage

**Per-job caps.** Every plan carries two hard caps, on calls and on decoded bytes, printed as `Hard caps`. The default is 1.5 times the estimate (at least 10 calls and 1 MB); `--max-calls` and `--max-mb` override it. The cap is checked before every request. A job at its cap stops with exit 2; it never raises its own limit.

**The ceiling.** FMP's published allowance is 150 GB per trailing 30 days. Our ceiling is half of that: 75 GB of decoded bytes per trailing 30 days. `plan` and `fetch` refuse when the ledger's trailing total plus the job's estimate is over the ceiling. `--ceiling-gb` changes the ceiling for one command; using it is a deliberate operator decision, not a way to get a job through.

**The ledger.** FMP returns no usage headers, so `governance/providers/fmp-usage.jsonl` is the only record of what we used. It is append-only, with one line per request actually sent, including retries and failed requests. It holds timestamps, dataset, job id, status and byte counts; never parameters or the key. Bytes are counted decoded. Whether FMP meters decoded or on-the-wire bytes is unverified, and decoded is the larger number, so the count errs towards stopping early. Compare the ledger with FMP's account dashboard from time to time. A ledger line that cannot be read makes every command that needs usage refuse (fail closed); a missing ledger reads as zero usage, which is why it is committed.

**The `usage` command.**

```bash
python3 scripts/backtest/fmp_ingest.py usage              # trailing 30 days
python3 scripts/backtest/fmp_ingest.py usage --days 7     # totals and tables for the last 7 days
python3 scripts/backtest/fmp_ingest.py usage --json       # the same report as JSON and nothing else
```

It reads the ledger only and writes nothing. It prints totals, the share of the ceiling and of the published allowance, usage by dataset and by day, the largest jobs, and the count of non-200 and truncated responses. The `Ceiling` line always describes the trailing 30 days, whatever `--days` says.

**Commit the ledger after every job** (standing operator decision):

```bash
git add governance/providers/fmp-usage.jsonl
git commit -m "chore(fmp): usage ledger through <what was fetched>"
```

**Reference sizes** (estimates from `docs/fmp/10-fmp-ingestion-strategy.md`; decoded bytes):

| Wave | What | Estimate |
|---|---|---|
| 1 | Global reference: symbol lists, `profile_bulk`, delisted companies, symbol changes, S&P 500 membership | Under 650 calls, under 260 MB. Actual on 2026-12-21: 192 calls, 142.3 MB |
| 2 and 5 | Corporate actions: US, 1,500 symbols; India, about 2,500 symbols | 4,500 calls, about 90 MB; 5,000 calls, about 50 MB |
| 3 and 6 | Statements: US, 1,500 symbols; India, about 500 symbols (research-only) | 9,000 calls, about 1.4 GB, plus as-reported 1,500 calls, about 1 GB; 3,000 calls, about 300 MB |
| 4 | US daily prices, 1,500 symbols, up to three windows each | Up to 9,000 calls, up to 9.9 GB |
| 1 to 6 | Everything | About 33,000 calls, about 13 GB (9% of the allowance) |

### Rate-limited endpoints (`min_interval_s`)

FMP limits its bulk endpoints separately from the per-minute allowance: on 2026-12-22 `eod-bulk` answered the
second call (0.2 s after the first) with HTTP 429 "Limit Reach. This is a bulk endpoint …". The catalog's
`min_interval_s` spaces a dataset's calls; `eod_bulk` and `income_statement_bulk` are at 300 s (one call per
5 minutes), so a 20-date `eod_bulk` job takes about 95 minutes. Leave at least that gap between two bulk jobs.
A 429 still stops the job; wait and resume by hand.

## 7. Troubleshooting

A line starting with `REFUSED` means nothing was sent or written. A Python traceback instead of a `REFUSED` line is a defect, not an operating condition: keep the output and do not retry in a loop.

**Plan and fetch**

| Symptom | Meaning | Action |
|---|---|---|
| `REFUSED        the estimate would take usage past the ceiling`, or `REFUSED: refusing to start: trailing-30-day fmp usage is …` | The ledger's trailing-30-day total plus this job's whole estimate is over 75 GB. The estimate counts the whole job, including responses already on disk | Run `usage` to see what used the allowance and on which days. Wait for old days to leave the window, or split the scope into smaller jobs. `--ceiling-gb` only as a recorded operator decision |
| `REFUSED: another ingest job holds …/.ingest.lock` | Another fetch is running, or one died and left its lock | Section 4, "A stale lock file" |
| `REFUSED: FMP_PROVIDER_API_KEY is not set (environment or .env)` | The key is absent, or shorter than 8 characters | Put it in `.env` or the environment (section 2) and rerun. Do not print it while checking |
| `REFUSED: usage ledger … line N is malformed` | The ledger cannot be read in full, so usage is unknown. Usually a bad merge or a hand edit | Restore that line from git history. Never delete lines to get past it: that undercounts usage |
| `Not started: add --yes to run this plan` | `fetch` was run without `--yes` | Read the plan, then add `--yes` |
| `REFUSED: … scope values are required for […]`, `unknown scope keys`, `unknown FMP dataset` | The flags do not match the catalog | Run `datasets` and use the `scope` column |
| `REFUSED: dataset '…' is for India (.NS/.BO symbols)…` or `… is for the US (no .NS/.BO symbols)…` | The market guard: a symbol does not belong to the dataset's market | Split the list by market; use the `_in` twin for `.NS`/`.BO` symbols (step 1) |
| `STOPPED        HTTP 429 received — job stopped; do not auto-resume` (exit 2) | FMP throttled the key. The response is recorded in the manifest and the ledger | Do not rerun now, and never from a loop. Check that nothing else is using the key, run `usage`, and compare with FMP's dashboard. Resume once, by hand, later. The real rate limit is unverified, so there is no known safe waiting time |
| `STOPPED        job call budget reached (N calls)` or `job byte budget reached (…)` (exit 2) | The per-job cap was hit. Common on paged datasets when the estimate was low | Rerun the same command (add `--ingest-date` if the UTC date changed). If a run makes no progress, raise `--max-calls` or `--max-mb` on purpose |
| `STOPPED        interrupted by operator` | Ctrl-C. The lock was released | Rerun to resume |
| `STOPPED        HTTP 401 received — the key or the subscription was refused; job stopped …` (also 402, 403) (exit 2) | FMP refused the key or the plan. The job stops at the first refusal instead of sending one failing request per item. The manifest line keeps FMP's message in `error_excerpt` (key scrubbed) | Check `FMP_PROVIDER_API_KEY` and the subscription. Rerun only after fixing it; the output says so instead of suggesting a resume |
| `STOPPED        the response file responses/… cannot be read (…)` (exit 2) | A stored response is damaged (for example a partial copy). It was left in place | Move that one file aside (do not delete it) and rerun: that request is fetched again |
| `REFUSED: N of M file(s) are iCloud-evicted (not on local disk); nothing was read.` | A resumed `fetch`, `validate`, `promote`, `snapshot` or an instrument-master command found evicted files it needs | Rerun the same command with `--hydrate`, or download the listed files one by one |
| `INCOMPLETE … at_row_cap_<N>_no_further_page` | The response held as many rows as the known cap, on an endpoint that cannot page. Rows are probably missing | The capped response is on disk, so a rerun gives the same result and that ingest keeps failing validation. Fetch narrower scopes (for calendars, shorter `from`/`to` windows) into a new ingest; find the window size with a trial first |
| `INCOMPLETE … at_row_cap_without_dates` or `at_row_cap_within_one_date` | A date-window page is at the cap and cannot be walked further back | Not fixable by rerunning. Record it; the catalog entry needs review |
| `INCOMPLETE … http_<status>` | A non-200 answer. 5xx was tried three times; 4xx once. `_manifest.jsonl` has `problem` and `error_excerpt` (the provider's message) for that request | 5xx: rerun later. A 4xx on one item: wrong symbol or parameter. The same 4xx on every item points at the key or the subscription, not the data: press Ctrl-C. A 400 at the end of `profile_bulk` is normal and is not shown as incomplete |
| `INCOMPLETE … max_pages_<N>_reached` | The list is longer than the catalog's `max_pages` for that dataset | Rerunning does not help. The catalog needs a higher limit, as a reviewed change |
| `INCOMPLETE … truncated_at_byte_cap` | One response was larger than the byte cap given to it: the dataset's `cap_bytes` in the catalog, or what was left of the job's byte budget, whichever is smaller. It is not kept, but it is counted in the ledger | If `job byte budget reached` follows, rerun, or raise `--max-mb`. Otherwise the catalog's `cap_bytes` is too small for this dataset: a reviewed catalog change |
| `INCOMPLETE … transport_error: …` | The network failed on all three attempts | Rerun |
| `INCOMPLETE … error_body: …`, `unparseable_body`, `unexpected_json_shape`, `rows_newer_than_requested_window` | HTTP 200, but the body is an error message, is not rows, or holds rows outside the window asked for | Read the message. Not kept, so a rerun asks again. If it repeats, it is a parameter, entitlement or provider problem: record it and do not promote |

**Validate**

| Symptom | Meaning | Action |
|---|---|---|
| `REFUSED: nothing has been fetched for dataset '…'` or `no ingest directory …` | No ingest for that dataset or date | Check the dataset name and `--ingest-date`; with `--trial`, check the trial name |
| `ERROR  last_run: the latest fetch run did not finish; rerun fetch to resume` | The last run stopped, left scope items unrequested, or had incomplete ones | Rerun `fetch` with `--ingest-date`, then validate again |
| `ERROR  completeness: scope item(s) are not completely on disk` | Replaying the paging rules over the files on disk did not reach the end. The example gives the reason per scope item | `response_not_on_disk`: a request failed, was never made, or its file is missing or corrupt. Rerun `fetch` with `--ingest-date`. Any other reason: see the `INCOMPLETE` rows above |
| `ERROR  required_fields: required field absent from rows (schema drift)` or `ERROR  field_types: value does not parse as its declared type` | FMP dropped or changed a field the catalog declares | Nothing is promoted and the raw files stay. Rerunning does not fix it. The catalog and any curator need a reviewed change |
| `ERROR  integrity: …` (file named in the manifest is not on disk, file with no manifest line, corrupt or hash mismatch, request hash mismatch) | The ingest directory is damaged or was edited | A file with no manifest line right after a crash: rerun `fetch`, which records it as recovered. Otherwise do not edit files to make it pass; fetch the dataset again into a new ingest |
| `ERROR  no_data: the ingest holds no rows at all` | Every response was empty | Check the scope; nothing to promote |
| `ERROR  symbol_matches_request`, `duplicate_dates`, `ohlc_sanity`, `split_ratio` | The provider's data is internally inconsistent | Do not promote. Record the examples from the report |
| `WARN` findings | Do not fail the gate | Read each one in step 5 |

**Promote and snapshot.** Every refusal is printed as `REFUSED: <message>` with exit 1, and nothing was written.

| Symptom | Meaning | Action |
|---|---|---|
| `dataset '…' has no registry entry; it is not approved` | No table for the dataset in the registry | Steps 4 to 6 |
| `dataset '…' is <STATE> in the registry; only PROMOTED or RESEARCH_ONLY can be built` | The entry is `QUARANTINED`, `VALIDATED` or `REJECTED` | A person reviews the gate report and changes the entry (step 6) |
| `registry dataset '…': …`, `cannot read registry`, `no dataset registry at …`, `… are not datasets in the catalog` | The registry file is missing or invalid. Every dataset is refused until it is fixed | Fix what the message names. Common: `approved_by` is a placeholder, `approved_on` is quoted or missing, the SHA is not 64 hex characters, `backtest_eligible = true` without `PROMOTED`, or `backtest_eligible = false` without an `eligibility_note` |
| `no ingest directory …; nothing to promote` | Wrong dataset or date | Check `--ingest-date` |
| `no gate report in …; run validate first, then have it approved` | The ingest was never validated | Steps 4 to 6 |
| `is approved for '…', not for this ingest's report '…'. Each ingest needs its own approval` | The registry names a different ingest's report. Often `--ingest-date` was left out and the latest ingest is not the approved one | Pass the approved date, or validate and approve this ingest |
| `the gate report on disk is not the one that was approved (approved …, on disk …)` | The report was regenerated after approval | Review the new report and update `gate_report_sha256` |
| `the gate report describes a different dataset or ingest` | The report file does not belong to this directory | Run `validate` again and have the new report approved |
| `the gate report's verdict is FAIL; only a PASS can be promoted` | A FAIL was approved | Fix the cause, validate to a PASS, approve the new report |
| `the ingest is damaged since validation: …` or `the ingest is damaged: …` | A response file is missing, stray or no longer matches its hash | Treat as the `integrity` row above. Do not promote |
| `the ingest changed after it was validated (responses were added or replaced)` | A fetch added responses after the report was written | Validate again and have the new report approved |
| `no curator is registered for dataset '…'` | The mapping to the lake table is not built yet | Wait for the dataset's curator story. `registry` shows which datasets have a curator |
| `… row N: …` (`not in the declared schema`, `is required and is empty`, `is not a <type>`, `raw_ref … is not a response in this ingest`), `returned an unusable file path`, `produced no rows` | The curator's output does not fit its declared schema | A defect in the curator or data it does not handle. Record the message; it needs a code fix |
| `FMP symbol '…' appears twice (…)` or `a profile has no symbol` (`profile_bulk`) | The landed profiles hold two rows for one symbol, or a row with none. The curator refuses the whole build by design | Do not edit the raw files. Record the message; a fresh ingest or a curator change is decided in review |
| `… exists but does not match its own record (…). It was left untouched` | A build directory with this id is on disk and its files differ from its `_build.json` | Investigate before anything else. Do not delete or repair it by hand |
| `… already exists; it was left untouched` or `appeared while this build was being written` | Two promotes ran at once | Run it once more; it will report the existing build |
| `writing Parquet needs pyarrow, which this interpreter does not have` | `promote` was run with bare `python3` | Rerun with `~/.pyenv/versions/3.11.8/bin/python` |
| `cannot import qe.data.snapshot (…)` | `snapshot` was run with an interpreter that cannot import `qe` | Rerun from the repository root with `~/.pyenv/versions/3.11.8/bin/python` |
| `no build of … exists; promote first`, `N builds exist (…); say which one with --build`, `no build '…' of …` | `snapshot` cannot tell which build to pin | Promote first, or pass `--build <id>` from the list |
| `build … does not match its own record (…); it will not be snapshotted` | The build's files changed after it was written | Investigate. Do not snapshot or repair it by hand |

**A command hangs**

| Symptom | Meaning | Action |
|---|---|---|
| A command not covered by the pre-flight (for example the probe) sits at about 0% CPU with no output | A file it needs was evicted from local disk by iCloud; the read blocks while macOS downloads it | Stop the command. List the evicted files of that one directory and download them one file per call. The folder form of `brctl download` does nothing. (`fetch`, `validate`, `promote`, `snapshot` and the instrument master stop with a list instead; use `--hydrate` there) |

```bash
D="backtest-data/quarantine/fmp/dataset=profile_bulk/ingest_date=2026-12-21/responses"
ls -lO "$D" | grep dataless                                              # evicted files show the flag "dataless"
find "$D" -type f -flags +dataless -print0 | xargs -0 -n 1 brctl download
```

Repeat the `ls` until it prints nothing, then rerun the command. Keep the `find` scoped to one directory.

## 8. Rules that never bend

- The key never appears in output, a log, a report, a commit or a prompt.
- Only a person approves. Nothing but a person edits `governance/providers/fmp-datasets.toml`, and `approved_by` names that person.
- `promote` writes only a new `build=<id>/` directory. No existing lake file, build or raw response is modified or deleted, by a command or by hand.
- A PASS is not an approval, and an approval covers one ingest.
- A job never raises its own caps, and a 429 is never resumed automatically.
- No wave is fetched before its plan is approved. FMP data is for personal research and is not committed to git (ADR-053).
- Nothing here changes paper or live trading. Backtesting recommends; a human promotes.

## 9. Instrument master

The instrument master (`lake/reference/instruments`, story E08-S1) is built from our own files. The commands below make no network call, read no key, and read no provider data.

```bash
python3 scripts/backtest/build_instrument_master.py report [--roots A,B] [--out FILE.md]
~/.pyenv/versions/3.11.8/bin/python scripts/backtest/build_instrument_master.py build [--roots A,B] [--out FILE.md] [--snapshot]
~/.pyenv/versions/3.11.8/bin/python scripts/backtest/build_instrument_master.py snapshot [--build ID]
```

| Command | Reads | Writes |
|---|---|---|
| `report` | Directory names under `<lake root>/ohlcv/market=/segment=/symbol=/interval=/year=` (default roots `lake` and `lake_v2/nse-cal-v1`; `--roots` overrides); `backtest-data/reference/symbol_map/equity_l.csv`; `backtest-data/reference/us_universe.json`. No Parquet file is opened, so it works while lake files are evicted | Nothing in the data folder. With `--out`, one markdown coverage report at the path you give, which must be outside `backtest-data/`. Ends with `REPORT ONLY` |
| `build` | The same | A new `backtest-data/lake/reference/instruments/build=<id>/` with `part-0.parquet` and `_build.json`. The same inputs give the same id, so a second run prints `already existed — nothing was written`. `--snapshot` also pins it |
| `snapshot` | One build (`--build ID` when several exist) | `backtest-data/lake/_snapshots/ds-<id>.json` |

Exit code 0 means done; 1 means refused (`REFUSED: …`: inconsistent inputs, a missing input file, `--out` inside the data folder). No existing lake file is modified or removed. The coverage report from story E08-S1 is `docs/fmp/evidence/E08-S1-instrument-master-coverage.md`.

Enrichment of the instrument master with FMP profiles is being added under story E12-S1 and is not covered here yet. Its flags (`--enrich-with-fmp-profiles`, `--preview-fmp-ingest`) already appear in `--help`; they are the only way these commands read provider data.

## 10. Refreshing datasets: `refresh-plan` (story E14-S1)

After a dataset's first ingest (its wave), later pulls follow a fixed refresh policy. `refresh-plan` tells you what is due and prints the exact `fetch` commands. It never fetches.

```bash
python3 scripts/backtest/fmp_ingest.py refresh-plan                                  # today (UTC), every dataset
python3 scripts/backtest/fmp_ingest.py refresh-plan --as-of 2027-01-04 --dataset splits_calendar
python3 scripts/backtest/fmp_ingest.py refresh-plan --symbols-out ~/fmp-refresh       # long symbol lists to files
python3 scripts/backtest/fmp_ingest.py refresh-plan --json                            # the same plan as JSON
```

No network, no key. It reads the landing area only: ingest directory names, each latest ingest's `_summary.json`, the `_manifest.jsonl` files of `eod_bulk` and the two calendars, and the landed calendar responses that choose symbols. It writes nothing, except one symbol file per long list in the directory given with `--symbols-out`, which must exist and lie outside `backtest-data/`. If a file it needs is iCloud-evicted it stops with the list (`REFUSED: N of M file(s) are iCloud-evicted …`); `--hydrate` downloads exactly those files.

**The policy** (from `docs/fmp/10-fmp-ingestion-strategy.md` section 3; code: `FMP_RULES` in `services/backtesting/providers/refresh.py`):

| Datasets | Cadence | How the refresh is scoped |
|---|---|---|
| `stock_list`, `statement_symbol_list`, `profile_bulk`, `available_exchanges`, `index_list`, `delisted_companies`, `symbol_changes`, `sp500_constituent`, `sp500_constituent_history` | Monthly (once per calendar month) | The whole list again |
| `exchange_market_hours`, `holidays_by_exchange` | Monthly | The same five exchanges: NSE, BSE, NYSE, NASDAQ, AMEX |
| `splits_calendar`, `earnings_calendar` | Weekly (7 days after the last ingest) | Dates from the day after the last covered day (at least the last 7 days) to today, in windows of at most 14 days, one command per window. A calendar has no backfill, so with no ingest yet its first week is proposed |
| `splits` (US), `splits_in` (India), `earnings` (US) | Weekly | Per symbol: universe symbols that appear in the splits or earnings calendar between the dataset's last ingest (at least 7 days back) and yesterday |
| `income_statement`, `balance_sheet_statement`, `cash_flow_statement` | Weekly | Per symbol, `period=annual,quarter`: US universe symbols with an earnings date in that span |
| `financial_statement_full_as_reported` | Weekly | Same, `period=annual` only (quarterly was not probed) |
| `income_statement_in`, `balance_sheet_statement_in`, `cash_flow_statement_in` | Weekly | Same rule over the Indian statements universe (research-only data) |
| `dividends` (US), `dividends_in` (India) | Monthly | Per symbol over the whole universe file. The dividends calendar caps at 4,000 rows per 30 days, so it is not used |
| `eod_bulk` | Daily | One date per weekday session after the newest date already landed, up to yesterday. Exchange holidays are not known offline: such a date comes back with few or no rows |
| `income_statement_bulk` | Quarterly (once per calendar quarter) | Whole-market capture of the two most recently ended calendar quarters (`--set year=… --set period=Q…`); gives new periods a `first_seen_at`. FMP's year and period labels for April–March fiscal years are unverified: run the first capture as a `--trial` |
| `profile`, `search_isin`, `eod_full`, `eod_non_split_adjusted`, `eod_dividend_adjusted`, `dividends_calendar` | On demand | No cadence |

Universe files (one symbol per line, `#` comments allowed): `docs/fmp/evidence/universes/us_universe.txt` (US), `in_universe.txt` (India), `in_top500.txt` (Indian statements). `--us-universe`, `--in-universe` and `--in-statements-universe` name other files.

**Statuses** in the table it prints:

| Status | Meaning | What to do |
|---|---|---|
| `DUE` | A refresh is due; its commands are listed below the table | Run each command as shown, read the plan, then add `--yes` |
| `NOT_DUE` | Not yet; the detail says when | Nothing |
| `NO_BASELINE` | Nothing has landed for this dataset. The first fetch is a doc 10 wave with its own approved plan; `refresh-plan` never proposes a backfill | Follow the wave's plan |
| `INCOMPLETE` | The latest ingest did not finish (from its `_summary.json`) | Resume it first, with its original command and `--ingest-date` (printed for datasets without a scope) |
| `RUNNING` | A fetch of this dataset's latest ingest holds the lock now | Wait for it |
| `WAITING` | A per-symbol refresh needs calendar days that have not landed | Fetch the calendar's refresh (listed when due), then run `refresh-plan` again |
| `NEEDS_UNIVERSE` | The universe file is missing | Create it or pass the flag |
| `ON_DEMAND` | No cadence | Nothing |
| `ERROR` | The plan for this dataset cannot be built, for example a universe file with symbols of the wrong market (the market guard) | Fix what the detail names |

The commands are printed **without `--yes`**: each one prints its plan and stops (`Not started`). The output ends with the estimated total and where trailing usage would stand against the ceiling. When a symbol list is longer than 25, the detail says so and the command needs `--symbols-out DIR`; the file is then `DIR/<dataset>-<date>.txt` and the command uses `--symbols-file`.

A refresh lands in a new ingest directory (the fetch date). That ingest is not covered by any earlier approval: validate it and have its gate report approved before `promote`, as in steps 4 to 6.

## 11. Offline backup of raw data (story E17-S4)

Raw FMP responses cannot be rebuilt: a re-pull returns today's view, not the view of the day it was taken (`docs/fmp/12-cost-and-capacity-assessment.md` section 7). iCloud sync is not a backup. Keep one offline copy and refresh it monthly, after the month's refreshes. The destination is your choice: an external disk, or another folder that iCloud does not sync.

```bash
python3 scripts/backtest/fmp_backup.py backup --dest /Volumes/<disk>/QuantEmbrace          # copy (write-once)
python3 scripts/backtest/fmp_backup.py backup --dest /Volumes/<disk>/QuantEmbrace --include-trials
python3 scripts/backtest/fmp_backup.py verify --dest /Volumes/<disk>/QuantEmbrace          # re-hash everything
python3 scripts/backtest/fmp_backup.py verify --dest /Volumes/<disk>/QuantEmbrace --backup 20270104T101500Z
```

No network, no key. It reads `backtest-data/quarantine/fmp/` (and `quarantine/fmp-trials/` with `--include-trials`), `governance/providers/fmp-usage.jsonl` and `governance/providers/fmp-datasets.toml`, and writes only under `<DIR>/quantembrace-fmp-backup/`, with the same relative paths.

| Rule | Behaviour |
|---|---|
| Write-once | A file already in the backup with the same SHA-256 is skipped. A new file is copied under a temporary name, synced to disk, renamed, read back and hashed, then made read-only. Nothing in the backup is ever overwritten |
| Files that grow | `_manifest.jsonl`, `_runs.jsonl`, `_summary.json`, gate reports, the ledger and the registry change legitimately. When one differs from every copy already in the backup, the new version is stored beside it as `<name>.backup-<ID>`; all versions are kept |
| Conflicts | Any other differing file (a stored response) is not copied. It is listed as `CONFLICT` and the command exits 2. A response never changes, so one side is damaged: compare the two copies and the ingest's `_manifest.jsonl` before anything else |
| Manifest | Each run writes `_backups/backup=<ID>.json` (every file: source path, path in the backup, SHA-256, size, `copied`, `identical` or `versioned`) and `backup=<ID>.json.sha256`. `<ID>` is the UTC time, `YYYYMMDDTHHMMSSZ` |
| Refusals (exit 1, nothing copied) | The destination does not exist (nothing is created, so a typo cannot fill the internal disk); it is inside the repository, inside `backtest-data/`, or inside `~/Documents`, `~/Desktop`, `~/Library/Mobile Documents` or `~/Library/CloudStorage` (iCloud-synced); a fetch holds `.ingest.lock`; the destination has less free space than the bytes to copy plus 10%; a source file is iCloud-evicted (the list is printed; `--hydrate` downloads exactly those files) |

It worked if `backup` exits 0 and prints `Files … copied, … stored as a new version, … already there (identical), 0 conflict(s)`, and `verify` then prints `Verdict        OK`. `verify` exits 2 and prints `PROBLEM      missing: …` or `PROBLEM      changed: …` for a file that is gone or no longer matches its manifest, and lists files no manifest names as `unlisted`.

A destination on the same physical disk as the repository protects against deletion and sync mistakes, not against losing the disk. Restoring is a manual copy back using the latest manifest; a restore command is `[PLANNED — not yet implemented]`.

## 12. Promote everything approved: `fmp_build_all.py` (ADR-055)

`scripts/backtest/fmp_build_all.py` promotes every dataset the registry approves, in dependency order, as one
step. It never approves anything. Use the research interpreter (`~/.pyenv/versions/3.11.8/bin/python`).

```bash
PY=~/.pyenv/versions/3.11.8/bin/python
$PY scripts/backtest/fmp_build_all.py plan                 # latest ingest, verdict, approved? — writes nothing
$PY scripts/backtest/fmp_build_all.py run --snapshot --out /tmp/fmp_build_all.md
```

Order of `run`:

1. reference: `delisted_companies`, `symbol_changes`, `sp500_constituent`, `sp500_constituent_history`
   (membership mapped with the newest schema-1 instrument master)
2. the US instrument extension (`instrument_us.build`) from that master and the step-1 builds
3. `sp500_constituent_history` again, mapped with the extension (a second build; it is the one snapshotted)
4. corporate actions, earnings, fundamentals and prices, mapped with the extension

A dataset the registry does not approve is reported as `refused` and skipped. A defect while curating (a curator or schema-rule error) is reported as `error`, never as a refusal. Exit code: 3 if anything errored, 2 if anything was refused, else 0. Re-running is safe: an existing build is reported as `already existed`.

`promote` itself (also through `fmp_ingest.py promote`) refuses a placeholder `DRESS REHEARSAL` approval unless the caller is a rehearsal, and the FMP adapter refuses the repository's data folder with any registry but `governance/providers/fmp-datasets.toml`.

**Dress rehearsal** (a scratch copy; nothing touches the real lake or registry):

```bash
R=/path/to/scratch
$PY scripts/backtest/fmp_build_all.py stage-rehearsal-root $R/root            # copies instruments + fmp_profiles
$PY scripts/backtest/fmp_build_all.py rehearsal-registry --data-root $R/root --out $R/registry.toml
$PY scripts/backtest/fmp_build_all.py run --data-root $R/root --registry $R/registry.toml --snapshot --out $R/report.md
```

The rehearsal registry approves every latest PASS report with `approved_by = "DRESS REHEARSAL - not an
approval"`. Refusals that protect the real lake: `run` against the real data folder with any registry but
`governance/providers/fmp-datasets.toml`; any registry carrying rehearsal approvals against the real data
folder; a rehearsal registry written under `governance/`. Never copy an entry from a rehearsal registry.

Large datasets: the price curator (`eod_full`) is written one file at a time (`Curator.streaming`), so
`promote` does not hold the whole table in memory.

## 13. Where to look

| Stage | Code | Design and evidence |
|---|---|---|
| Command line, exit codes | `scripts/backtest/fmp_ingest.py` (`--help` on any subcommand) | `docs/fmp/09-provider-integration-design.md` sections 4 to 6 |
| Datasets, row caps, paging | `services/backtesting/providers/fmp/catalog.toml`, `providers/catalog.py`, `providers/paging.py` | `docs/fmp/05-fmp-api-verification-results.md` section 10 |
| Fetch, lock, resume, manifest | `services/backtesting/providers/ingest.py`, `providers/transport.py` | `docs/fmp/09-provider-integration-design.md` |
| Caps, ceiling, ledger, `usage` | `services/backtesting/providers/usage.py`, `providers/fmp/__init__.py` | `docs/fmp/10-fmp-ingestion-strategy.md`, `docs/fmp/12-cost-and-capacity-assessment.md` |
| Gate report | `services/backtesting/providers/validate.py`, `providers/fmp/checks.py` | `_gate_report.md` in each ingest |
| Approval | `governance/providers/fmp-datasets.toml` (its header comment), `providers/registry.py` | ADR-046 in `docs/fmp/13-architecture-decision-records.md` |
| Promote, builds, snapshot | `services/backtesting/providers/promote.py`, `providers/fmp/curators.py`, `qe/data/snapshot.py` | `docs/fmp/08-canonical-data-model.md` |
| Key handling | `services/backtesting/providers/credentials.py` | `CLAUDE.md`, "FMP data provider" |
| Instrument master | `scripts/backtest/build_instrument_master.py`, `services/backtesting/instrument_master.py` | `docs/fmp/evidence/E08-S1-instrument-master-coverage.md` |
| Refresh policy, `refresh-plan` | `services/backtesting/providers/refresh.py` (`FMP_RULES`), `scripts/backtest/fmp_ingest.py` | `docs/fmp/10-fmp-ingestion-strategy.md` section 3 |
| Offline backup | `scripts/backtest/fmp_backup.py` | `docs/fmp/12-cost-and-capacity-assessment.md` section 7 |
| Waves, order of work, stories | — | `docs/fmp/10-fmp-ingestion-strategy.md`, `docs/fmp/14-implementation-roadmap.md` |
