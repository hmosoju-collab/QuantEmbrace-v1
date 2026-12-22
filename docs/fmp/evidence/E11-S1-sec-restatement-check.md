# E11-S1 — SEC EDGAR check of FMP's US statements (originals vs restatements)

**Status: **Run 2026-12-22 — verdict LOOKAHEAD_MATERIAL** (see `E11-S1-sec-restatement-results.md`).** The tool is built and tested on fixtures. No request has been sent to
SEC and no SEC data is on disk. Operator approval to build it: 2026-12-22. The results will be written to
`docs/fmp/evidence/E11-S1-sec-restatement-results.md` and `.json`, next to this page.

## The question

Review finding #8: FMP may serve RESTATED values under the ORIGINAL filing date. For example, AAPL FY2009
differs on every line item between FMP's standard statement and its as-reported one (see
`E11-S1-us-statements-preview.md` §4). A `FILED` row's `available_at` comes from that filing date. If the
value is a later restatement, the lake makes it visible before it was public (lookahead). Until this is
measured, the three US statement builds stay `backtest_eligible = false`:

| Statement | Build |
|---|---|
| income | `lake/fundamentals/dataset=income_statement/build=38589d0e972f2ac4` |
| balance | `lake/fundamentals/dataset=balance_sheet_statement/build=04c6bfa65b6e4e01` |
| cash flow | `lake/fundamentals/dataset=cash_flow_statement/build=d71704886687e0ef` |

## How it measures

The source of truth is SEC XBRL company facts (`https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json`).
Each fact has its own period (`start`/`end`) and its filing (`accn`, `form`, `filed`). For each FMP row and each
mapped line item, the tool works as follows:

- It aligns the row with SEC facts by period dates, not by `fy`/`fp` labels. Annual facts must be 350–380 days
  long, quarterly facts 80–100 days, and balance-sheet items are instants. The end date must be within 7 days.
- It finds SEC's first-filed value and every later value. A first value filed more than 180 days (annual) or
  120 days (quarter) after the period end is a comparative, not the original.
- It classifies the row:

| Class | Meaning |
|---|---|
| OK | FMP equals the original |
| LOOKAHEAD_RISK | FMP equals a later restatement filed after FMP's filing date |
| RESTATED_BUT_DATED | FMP equals a later value, but its date is on or after that filing |
| SPLIT_ADJUSTED | per-share value, whole-number ratio to the original |
| DEFINITION_OTHER | FMP equals neither the original nor a later value |
| NO_SEC_FACT | SEC has no fact for this item and period |
| NO_SEC_ORIGINAL | SEC's first value is a late comparative, not the original |
| NO_FMP_VALUE | FMP has no value for this item |

The tags come from `curators_fundamentals.AS_REPORTED_TAGS`, plus capex
(`PaymentsToAcquirePropertyPlantAndEquipment`, compared on magnitude). `total_debt` is not mapped. Values
agree within 0.5 %.

The report gives rates per line item, per era (period-end year), per filing year, per frequency, per fiscal
period, per sector and per company. It includes examples and what the result would mean for
`backtest_eligible`.

**Pre-registered reading (fixed before any SEC data was fetched).** The rule applies to FILED rows, counting
only the comparable classes:

- At least 1,000 comparisons, else the result is INCONCLUSIVE.
- The pooled LOOKAHEAD_RISK rate must be 1 % or less.
- Every line item with 100 or more comparisons must have a rate of 2 % or less.
- Otherwise the result is LOOKAHEAD_MATERIAL, and the builds stay ineligible.

The script never edits `governance/providers/fmp-datasets.toml`. Eligibility stays a person's decision.

## What the operator runs

1. **Optional preview (no network, writes nothing).** It prints the sample, the lake files and the request count:

   ```bash
   ~/.pyenv/versions/3.11.8/bin/python scripts/backtest/sec_restatement_check.py plan
   ```

2. **Set the User-Agent** in `.env`, in the form SEC requires: an organisation or name, then a contact email.
   The script reads it only when `--fetch` is given. It is never printed, logged or written (the ingest records
   only "set").

   ```
   SEC_USER_AGENT="<organisation or name> <contact email>"
   ```

3. **Fetch and report:**

   ```bash
   ~/.pyenv/versions/3.11.8/bin/python scripts/backtest/sec_restatement_check.py run --fetch
   ```

**If the fetch stops** (exit 2: a 403 or 429, a network error, or the cap), rerun to resume. Nothing already
cached is requested again:

```bash
~/.pyenv/versions/3.11.8/bin/python scripts/backtest/sec_restatement_check.py run --fetch --resume
```

**To re-report from the cache** (no network, no User-Agent):

```bash
~/.pyenv/versions/3.11.8/bin/python scripts/backtest/sec_restatement_check.py run --resume
```

Without `--fetch`, or with `--fetch` but no valid `SEC_USER_AGENT`, the script refuses (exit 1) and sends nothing.

## Requests and data volume

From `plan` on 2026-12-22, which used the lake only and made no requests:

**Requests: 60.** That is one company-facts request for each of the 60 sampled companies (60 distinct CIKs).
All 60 CIKs come from the FMP profiles build (`lake/reference/fmp_profiles/build=9890871900372f68`), so SEC's
`company_tickers.json` is not needed. It costs one more request only if `--fetch-tickers` is given. The hard
cap is 61 requests. Pacing is at most 4 requests/s (SEC allows 10/s), so the fetch takes at least 15 s plus
transfer time.

**Data volume [ESTIMATE, not measured].** One company-facts JSON is about 0.5–1 MB for a small filer, 2–5 MB
for a typical large cap, and up to about 15 MB for the largest filers (big banks, long-history conglomerates).
For this sample:

| | Estimate |
|---|---|
| Uncompressed | about 180 MB typical (range 60–900 MB) |
| On disk (gzip, about 8×) | about 22 MB typical |
| Transferred (gzip) | about the same as on disk |

The cache is written to `backtest-data/raw/sec_companyfacts/ingest=<UTC timestamp>/`:

- `CIK##########.json.gz`, one per company
- `_manifest.jsonl` (status, bytes and SHA-256 per company)
- `_ingest.json`

The first run will record the actual sizes in the manifest.

**Lake reads.** 360 statement files: 60 symbols × 3 statements × 2 frequencies. Each is checked against its
build's `_build.json` (size and SHA-256), and the run also reads the profiles build. None was iCloud-evicted
on 2026-12-22. If any is evicted at run time, the run stops with a list; `--hydrate` downloads exactly those
files, one at a time.

## The sample (default; seed `e11-s1-sec-restatement`)

The sample is stratified by sector and FMP history length, with US-domiciled filers only, and AAPL is always
included. Composition: 20 companies with 30 or more years of history, 20 with 17–29 years and 20 with 16 or
fewer. Every sector has 3–6 companies.

AAPL NG AA IP ECHO FOXA OMC TPR BFI ANF INGR KVUE KMB PXD AR CTRA PRU TW RJF DXCM OM IDXX RSG OTIS GWW EQIX CBL
WELL VRSK ML CIEN NRG EVRG ES OC FBIN MOS NFLX TWTR VZ EBAY WH WHR BG GO ADM CNX CHK VLO BLK FG AGM CNC EQ CAH
ATI STI WAB KW RCA

Known in advance: BLK (CIK 0002012383) and BG (0001996862) carry their post-reorganisation CIKs. FMP stamps
the current CIK on every row, so their earlier periods will show as NO_SEC_FACT, and the successor's
comparatives as NO_SEC_ORIGINAL. These rows are excluded from the rates and visible in the per-company table.

## Files

- `scripts/backtest/sec_restatement_check.py`: the tool.
- `tests/backtest/test_sec_restatement_check.py`: 21 tests on fixture company facts and a miniature lake. They
  cover the original, restated, restated-but-dated, split, other, missing-tag, missing-original and tag-switch
  cases. They also cover fiscal-period alignment (dates, not `fy` labels), quarter versus year-to-date facts,
  balance-sheet instants and the verdict rule. On the fetch side, they test:
  - the refusals without `--fetch` and without a valid `SEC_USER_AGENT`;
  - pacing, the cache and resume, stop-on-429 and the request cap;
  - that the User-Agent never appears in stdout, stderr, logs, the cache or the report.

  The tests make no network call and never read the real `.env`.
