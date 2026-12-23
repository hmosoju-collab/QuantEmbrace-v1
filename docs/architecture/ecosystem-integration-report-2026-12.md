# Ecosystem Integration Report: AI Equity Intelligence + QuantEmbrace

_Research report and architecture proposal · 2026-12-06 · single-owner, self-use system_
_Status: **proposal only.** Nothing here has been built, connected or approved. No broker was contacted, no order was placed, and no code changed in either repository._

---

## 0. How to read this

The report answers one question: *how do the two platforms become one self-use ecosystem that researches, decides and executes trades automatically, safely and lawfully, for a resident Indian trading NSE and US equities?*

- §1 is the answer in one page.
- §2–§3 describe what exists today (with file paths) and where the gaps are.
- §4–§6 are the proposed architecture: the target design, the data contract and the execution path.
- §7 covers regulation and tax for a resident Indian. **None of it is legal or tax advice:** every figure carries its source, and conflicting sources are marked _verify_.
- §8–§10 cover safety, AI and operations.
- §11–§12 are the governance changes and the phased roadmap.
- §13 lists the risks and open questions; §14 lists the sources.

Repository shorthand:

- **AEI** is `~/ai-equity-intelligence`: the US research platform.
- **QE** is this repository: the trading platform.

Paths are relative to each repository root.

---

## 1. Executive summary

### Verdict

Integration is feasible and worth doing. The two platforms are complementary:

- **AEI** is a strong *research and data* system: licensed US data, fundamentals, valuation, screening, earnings and news, and a grounded Claude assistant. It cannot trade, by design.
- **QE** is a strong *decision and safety* system: one deterministic engine, a journal, pre-registered gates, a kill switch and a live gate. It is missing exactly what AEI has (fundamentals, news, a licensed US feed), and it **cannot yet execute a real order**: `LiveBroker` is an empty shell.

The right ecosystem keeps both repositories independent and couples them through **one versioned, file-based data contract (the "Research Signal Exchange", RSX)**:

- AEI produces research snapshots.
- QE consumes them through quarantine and validation, turns them into point-in-time evidence and factors, and remains the **only** place where target weights become orders.

### Honest caveat

Automation magnifies whatever edge exists, including a negative one. The current evidence is weak:

| Book | Latest evidence | Source |
|---|---|---|
| NSE delivery factor book | Edge decayed: Sharpe 1.60 (2020–22) → 0.61 (2023–26); forward −7.16% against benchmark +2.09% | `memory/decisions.md` (ADR-042 evidence), `governance/research-eliminated-families.yaml` |
| NSE momentum factor book | Forward +6.23%; Forward Factor Gate at 6/12 months, eligible ~Dec-2026 | `docs/live-readiness/forward-factor-validation-gate.md` |
| US RPLITE (SPY/TLT/GLD) | 2006–26 Sharpe 0.78, CAGR 7.18%, max DD −21.3%; mean monthly alpha against SPY −0.22% | `docs/strategy/us-qc-candidate-report.md` |

**Holding a broad index is the null strategy** every automated book must beat after costs **and after tax** (§7.4). Build the plumbing in an order that produces value even if no strategy ever passes a gate: better research data, a reliable paper cadence and clean reconciliation. Then let the gates decide whether real money moves.

### Recommended architecture

```
 AEI (research, US)                       QE (decide + execute, NSE + US)
 ───────────────────                      ──────────────────────────────────────────────
 Alpha Vantage ─► ingest ─► analytics      NSE bhavcopy / Kite ─► Parquet lake ◄─ US EOD (Yahoo+Nasdaq)
                  screener, AI                                        ▲
                     │                                                │ promote
                     ▼  daily, after close                            │
              RSX snapshot (files, ──────────► quarantine ─► validate ─┘
              manifest + SHA-256)                                   │
                                                      qe.research / qe.ai (advisory)
                                                                    │
                                              Strategy → target weights → qe.risk → kill switch
                                                                    │
                                                   LiveGateToken (per market, per config)
                                                                    │
                                          OMS: Zerodha adapter (NSE)   IBKR adapter (US)
                                                                    │
                                             journal → reconciliation → reports
                                                                    │
                              (US positions only) holdings CSV ─► AEI risk views
```

### Owner decisions needed (stop-list items are marked ⛔)

| # | Decision | Recommendation |
|---|---|---|
| D1 | AEI may produce a **consumer-neutral "research snapshot export"** (files only, no network push, no trading wording) | Yes. Done this way, AEI never names QE, so AR-2026-018 stays intact (§11.1) |
| D2 | QE adopts **ADR-044: RSX consumption and ecosystem boundaries** | Yes |
| D3 | ⛔ **US broker.** Robinhood is ruled out (it requires US residency), which voids the ADR-041 addendum P6a by its own clause | Confirm eligibility in writing with **IBKR (default)** and Alpaca; add an ADR-041 P6c IBKR adapter |
| D4 | ⛔ **Always-on host with a static IP** (required for Kite order APIs) | Small EC2 instance in ap-south-1 with an Elastic IP; alternative: a home mini-PC on an ISP static IP |
| D5 | **Automation level per market** (§5.1) | NSE: L2 (stage and approve), then L3 after a clean pilot. US: L1 (manual), then L3 via IBKR |
| D6 | ⛔ **Capital caps per market** for the pilots | Small, fixed caps; step up only after N clean months. US cap below the estate-tax exposure line (§7.3) |
| D7 | ⛔ Run AEI's pending **live packs** (Alpha Vantage key from your own environment) | Required before RSX carries real data |
| D8 | ⛔ **CA review** of the LRS, tax and Schedule FA design before any US live order; add an **after-tax** metric to *future* gates | Yes |

### Top five risks

1. **No demonstrated edge.** Automation without a passed gate is gambling with extra steps.
2. **Missing execution layer.** QE has no order lifecycle, partial fills or reconciliation (§3.2). This is new code in the money path.
3. **Operational fragility.** The `qe` cadence has stalled since 2026-07-15, the lake lives in iCloud, the system runs on a laptop that sleeps, and Kite needs a manual daily login.
4. **Point-in-time and survivorship gaps.** AEI's as-known-date reads are design-only (ADR-035 d5); QE's 75 US mega-caps are survivorship-biased.
5. **Cross-border tax and regulation.** LRS (cash only), TCS, Schedule FA, US estate tax and the SEBI retail-algo rules. Tax drag on monthly rebalancing may exceed the alpha.

---

## 2. Current state of both platforms

### 2.1 AEI: research platform (US)

| Area | State | Where |
|---|---|---|
| Stack | Python ≥3.11, FastAPI, **SQLite (WAL), schema v18**, Next.js 16 static UI, Docker (`api` on 127.0.0.1:8780, read-only filesystem) | `pyproject.toml`, `compose.yaml`, `src/equity_intel/migrations/` |
| Scheduler | Local **Airflow 3.3.2** (dev-only, ADR-039): `aei_daily_after_close` at 00:10 NY Tue–Sat, catch-up, weekly company, pre-open readiness | `airflow/` |
| Ingestion | Alpha Vantage adapter **built from documentation; never run live** (live packs are owner-only and pending). Datasets: daily and adjusted prices, OVERVIEW, statements, EARNINGS, EARNINGS_CALENDAR, NEWS_SENTIMENT, 15 ETF proxies | `src/equity_intel/alpha_vantage.py`, `datasets.py`, `runner.py` |
| Analytics | Pure-Decimal, versioned formulas: returns, indicators, breadth, ratios, Piotroski, Altman Z, DCF (assumptions you supply), compare, risk | `src/equity_intel/analytics/` |
| Screener | Up to 12 AND criteria over `snapshot_metric`; saved screens | `screener.py`, `screen_metrics.py` |
| Holdings and risk | `holding` table (symbol, qty, date, note; **no broker or account column, by design**); weights, HHI, vol, beta, drawdown; CSV import and export | `holdings.py`, `portfolio_risk.py`, `holdings_csv.py` |
| Alerts | Six rule types; in-app only; **no push, email or webhook** | `alerts.py`, `alert_eval.py` |
| AI | Gateway pinned to `claude-opus-5-5`; monthly USD budget (warn at 80%, block at 100%); grounding check (every number must be cited); advice words blocked | `src/equity_intel/ai/` |
| MCP | `aei-research`: 10 tools, all read-only, SELECT-only authorizer; runs against a **backup snapshot** | `src/equity_intel/mcp/`, `docs/runbooks/MCP.md` |
| External interfaces | Loopback-only GET JSON (`/api/v1/...`, OpenAPI available); writes need a session cookie and CSRF; **no CORS, no machine auth, no outbound feed**; exports: holdings CSV, report Markdown | `src/equity_intel/web/` |
| Provenance | `source_provider`, `retrieved_at_utc`, `currency`, `adjusted`, finality, supersede-not-edit history, `calc_run` with formula version and SHA-256 inputs digest | `store.py`, ADR-003, ADR-017 |
| Point-in-time | **Design only** (ADR-035 d5: valid, knowledge and availability time). Reads have no "as known on" date | ADR-035 |
| Hard boundaries | No brokerage, orders or automated trading (CLAUDE.md §2, mandate §4/§5, charter); the charter also **excludes Indian exchanges**; tests block broker tool names and non-loopback network | `docs/governance/DEVELOPMENT_MANDATE.md`, `docs/product/PRODUCT_VISION_AND_CHARTER_v1.0.md`, `tests/test_ai_tools.py`, `tests/test_holdings.py` |
| Cloud | Terraform for one private EC2 instance (ADR-026) and CloudFront/WAF (ADR-041), **checked offline; never applied** | `infra/terraform/` |

### 2.2 QE: trading platform (NSE first, US partially)

| Area | State | Where |
|---|---|---|
| Engine | `qe` v2: one deterministic process, three clocks (Sim, Wall for paper, "live" = Wall + LiveBroker), frozen content-hashed `RunConfig`, monthly end-of-day rebalances | `qe/cli.py`, `qe/clock.py`, `qe/config.py`, `qe/engine/` |
| Journal | Create-only JSONL per session; `SESSION_START` pins config hash, code SHA and `data_snapshot_id`; readers reject gaps in `seq` | `qe/journal.py`, `qe/data/snapshot.py` |
| Strategies | `Strategy.rebalance(ctx) -> target weights`; `factor_book` (NSE delivery%, 12-1 momentum), `risk_parity_lite` (US) | `qe/strategy/` |
| Risk | Long-only, weight cap, gross ≤1.0, cash ≥0, optional max positions and turnover; a crashing check counts as a rejection; drawdown and staleness auto-halts | `qe/risk.py` |
| Kill switch | File flag, idempotent, auto predicates; `qe drill` proves the halts | `qe/killswitch.py`, `qe/livecheck/drills.py` |
| Live gate | Six checks (≥12 forward months, ≥3 clean paper sessions, lake ≤7 days, operator approval, kill switch clear, forward-gate pass bound to the config hash); token lifetime 24h; **currently refuses (5 of 6 failing)** | `qe/live_gate.py`, `governance/live-gate/` (README only) |
| Costs | NSE delivery stack (STT, exchange, SEBI, stamp, GST, 5 bps slippage); US stack (SEC §31, FINRA TAF, $0 commission, 5 bps) | `qe/costs.py` |
| Data lake | Parquet `ohlcv/market={NSE,US}/...`; NSE bhavcopy 2016→; US 23 ETFs + 75 mega-caps 2005→ (Yahoo primary, Nasdaq verifier); quarantine → validate → promote; versioned NSE calendar; corporate-action *flagging* | `qe/data/lake.py`, `scripts/backtest/`, `governance/calendars/` |
| AI layer | `qe.ai` (ADR-043): offline, advisory, **AI weight 0**, contamination rule, forward shadow gate (unsigned DRAFT); **fundamentals and sentiment tools return UNAVAILABLE** | `qe/ai/`, `qe/ai/tools/unavailable.py` |
| v1 stack | Kafka microservices: **frozen fallback**, decommission gated. Holds the only real broker code: Zerodha (rate limiter, idempotency tag, daily login) and Alpaca (812 lines, open ALPACA-FIX bug) | `services/` |
| Cloud | Terraform (ap-south-1: VPC, EC2 ASGs, DynamoDB, monitoring); **never deployed** | `infra/terraform/` |

### 2.3 What each side lacks that the other has

| QE lacks | AEI has |
|---|---|
| Fundamentals source (QE-AI-004 open) | Statements, ratios, Piotroski, Altman, valuation, peers, all with provenance |
| News and sentiment for recent windows (corpus ends 2026-07-14, NSE only) | Alpha Vantage NEWS_SENTIMENT per ticker |
| Earnings calendar (NSE API 404s) | EARNINGS and EARNINGS_CALENDAR (US) |
| Licensed US price source (Yahoo is LOW trust) | Alpha Vantage subscription: a third, licensed cross-validation source |
| Survivorship-aware US universe | S&P 500 / NASDAQ 100 membership intervals |
| A research UI | Next.js research UI, screener, reports |

| AEI lacks (and should keep lacking) | QE has |
|---|---|
| Orders, brokers, automation (forbidden) | Engine, risk, kill switch, live gate, journal |
| Point-in-time discipline | `Context.at` no-lookahead panel, `knowledge_ts` evidence, snapshot ids |
| Indian-market coverage (charter excludes it) | NSE lake, calendar, cost stack |

---

## 3. Gaps that block a working ecosystem today

### 3.1 Already known and tracked in QE

- **QE-OPS-001:** the `qe` paper cadence has stalled since 2026-07-15. The Jul, Aug and Sep rebalances were missed, `last_rebalance` is null, and the decommission gate is stuck at 2 of ≥3 clean sessions (`docs/architecture/remaining-tasks.md`).
- **QE-HYG-001:** 97 iCloud `* 2.*` duplicates break a security test.
- **QE-AI-001 / QE-AI-004:** a real LLM backend and a fundamentals source.
- **Security finding:** an Anthropic key was reused after being exposed in chat and **should be revoked** (`docs/architecture/first-real-fast-research-run-2026-09-30.md` §K). This is owner-only.

### 3.2 Newly surfaced for this report (execution side)

| Gap | Evidence | Why it matters |
|---|---|---|
| **No order lifecycle** | `LiveBroker` has no methods (`qe/execution.py:130-154`); `execute_rebalance` assumes instant whole fills at the close (`qe/engine/core.py:33-112`); `RunConfig.mode` only allows `null|sim|paper` (`qe/config.py:109`) | Real brokers reject, partially fill, time out and disconnect. An OMS layer with reconciliation is mandatory before any live order |
| v1 Zerodha client defaults to **MIS** (intraday) | `services/execution_engine/brokers/zerodha_broker.py` (product mapping) | Delivery books need **CNC**; MIS positions are auto-squared-off |
| **No NYSE holiday calendar** | US trading days are inferred from data | Fails the "unknown date → fail closed" rule the NSE side honours |
| **No currency or FX fields** | Only the display symbol changes (`qe/reporting/session_report.py`) | A two-market book needs INR and USD NAV and a consolidated view |
| **Likely US timezone bug** | `LiveLakeFeed.load` calls `load_panel` without `tz` and defaults to IST (`qe/data/feed.py:90`) | A real US paper session could label a 16:00 New York bar as the next day |
| **US universe-validation bypass** | `services/shared/universe/order_validator.py:89-120` lets non-NSE paper orders through with a warning | A known live-safety gap (ADR-041 P6) |
| **Stale lake and journals** | Last lake write 2026-07-14, last paper journal 2026-07-15 | The live gate's "lake ≤7 days" and "≥3 clean sessions" cannot pass |
| **Ops tooling is v1-only** | The Makefile has no `qe` targets; Terraform never applied; lake in iCloud | Automation needs a repeatable, always-on runbook |

### 3.3 AEI-side prerequisites

- **Live packs M0–M7 not yet run.** AEI has never fetched live from Alpha Vantage, so RSX would carry no real data until they pass (`docs/runbooks/LIVE_PACK_M*.md`).
- **Point-in-time reads are design-only** (ADR-035 d5). RSX must therefore derive `knowledge_ts` itself (§4.4) rather than trust "current" values.
- The `api` container has a **read-only filesystem**, so an export needs a bind-mounted output directory. That is a small AEI ADR.

---

## 4. Target ecosystem architecture

### 4.1 Design principles

1. **Two repositories, one contract.** No merge, no shared database, no runtime calls between them in the order path. Coupling is a versioned file snapshot that QE *pulls*.
2. **One decision engine.** Only `qe` turns information into target weights and orders (ADR-037). AEI never sees an order, a position size decision or a broker.
3. **Port, don't bridge** (ADR-041). Research ideas from AEI screens, LEAN or `qe.ai` enter `qe/strategy/` only as ported, pre-registered strategies.
4. **Untrusted until promoted.** RSX data goes through QE's existing quarantine → validate → promote path. AEI's own provenance is necessary but not sufficient.
5. **Point-in-time or nothing.** Every value carries the time it *could have been known*. Anything that cannot be dated is excluded from backtests.
6. **AI explains, never trades.** AI output stays at weight 0 until a forward shadow gate signed by the owner says otherwise (ADR-043).
7. **Fail closed and stay reproducible.** Stale, unknown-version or hash-mismatched snapshots stop the pipeline. Every run pins its RSX snapshot id next to its `data_snapshot_id`.
8. **Capital protection before trade count before profit.** Unchanged.

### 4.2 Layers and responsibilities

| Layer | Owner | Components |
|---|---|---|
| L1 Market data | QE (prices), AEI (US fundamentals, news) | NSE bhavcopy, Kite quotes (live only), Yahoo/Nasdaq US EOD, Alpha Vantage via AEI |
| L2 Research | Both | AEI analytics, screener and assistant; `qe.research` studies, walk-forward and gates; `qe.ai` agents |
| L3 Contract | Shared spec, AEI produces, QE consumes | **RSX v1** (§4.3–4.6) |
| L4 Decision | QE only | `qe/strategy/*` produces target weights; `portfolio.net_targets`; `size_targets` |
| L5 Risk and gates | QE only | `qe.risk`, kill switch, per-market forward gates, `LiveGateToken`, capital caps |
| L6 Execution | QE only | New OMS layer: order state machine, idempotency, adapters for Zerodha (NSE) and IBKR (US) |
| L7 Journal and feedback | QE (US positions mirrored to AEI) | Journals, reconciliation, `qe report`, post-trade analyst; holdings CSV into AEI |
| L8 Operations | Owner + both | Always-on host, schedulers, secrets, monitoring, backups |

### 4.3 RSX v1: transport and layout

A shared directory outside both repositories and **outside iCloud**, on the trading host:

```
$ECOSYSTEM_ROOT/exchange/rsx/v1/
  snapshots/
    rsx-20261207-3f9a1c0d2b7e4a61/        # date + first 16 hex of manifest SHA-256
      manifest.json
      fundamentals.jsonl                  # statement line items, per period
      metrics.jsonl                       # ratios, Piotroski, Altman, valuation, peer medians
      earnings.jsonl                      # history with reportedDate, surprise
      earnings_calendar.jsonl
      news_sentiment.jsonl                # per ticker, scores only (no article text)
      universe_membership.jsonl           # index membership intervals
      prices_adjusted.jsonl               # optional: third-source cross-check
  LATEST                                  # text file naming the newest complete snapshot
```

- AEI writes into a temporary directory and renames it at the end, so a snapshot is atomic and append-only. A finished snapshot is never modified.
- QE reads with a plain file reader in `scripts/`; `qe.ai` keeps its no-network rule.
- Snapshot cadence: daily, as a new task after `aei_daily_after_close`, plus a weekly full snapshot after `aei_weekly_company`.

**Why files rather than AEI's HTTP API or MCP?**

- QE needs byte-reproducible inputs for `data_snapshot_id` and journal pinning.
- AEI's API is loopback-only, has no machine authentication, and serves *current* values.
- AEI's MCP reads a backup and is designed for an LLM client.
- Files keep the two systems' failure domains apart: AEI can be down while QE trades on the last good snapshot, inside its staleness limit.

### 4.4 RSX v1: record schema

Every row carries the common envelope:

| Field | Type | Rule |
|---|---|---|
| `rsx_version` | string | `"1"`. QE rejects unknown major versions |
| `entity` | enum | `fundamental`, `metric`, `earnings`, `earnings_calendar`, `news_sentiment`, `membership`, `price_adjusted` |
| `symbol`, `market` | string | `market` is always `"US"` (AEI's universe) |
| `field`, `value` | string, decimal-string or null | Never a float. Null comes with `null_reason` (AEI's "not calculable — …"). **Never fabricated** |
| `unit`, `currency` | string | `USD` or a ratio unit; from AEI's `currency` and `currency_source` |
| `period_end`, `period_type` | date, enum | `FY`, `FQ` or `TTM` for statements and metrics |
| `source_provider`, `source_dataset`, `source_function` | string | For example `alpha_vantage`, `company.income_statement`, `INCOME_STATEMENT` |
| `retrieved_at_utc` | timestamp | When AEI fetched it |
| `knowledge_ts_utc` | timestamp | **When it could first have been known** (rules below) |
| `knowledge_basis` | enum | `RETRIEVAL`, `REPORTED_DATE` or `LAGGED_ESTIMATE` |
| `version`, `supersedes` | int, row key | Restatements are new versions; old rows stay (AEI ADR-003) |
| `finality` | enum | AEI's finality label |
| `formula_version`, `calc_inputs_digest` | string | For derived metrics (AEI `calc_run`) |

**`knowledge_ts` rules (the heart of no-lookahead):**

1. **Forward data** (collected live after RSX starts): `knowledge_ts = retrieved_at_utc`. This is conservative and correct.
2. **Earnings history:** `knowledge_ts = reportedDate` at the US market close (16:00 New York, converted to UTC). Basis `REPORTED_DATE`.
3. **Statement line items and ratios backfilled from history:** take the matching quarter's `reportedDate` from EARNINGS when available. Otherwise use `period_end + 75 days` for quarters and `+ 90 days` for fiscal years, basis `LAGGED_ESTIMATE` (the lag is a documented assumption; tune it only through a pre-registered study).
4. **Derived metrics:** `knowledge_ts = max(knowledge_ts of all inputs)`, including the price used.
5. **News sentiment:** `knowledge_ts = article time_published`, and never earlier than the retrieval time for forward data.

### 4.5 RSX v1: manifest

```json
{
  "rsx_version": "1",
  "producer": "aei-research-export",
  "producer_code_sha": "…",
  "schema_sha256": "…",
  "created_at_utc": "2026-12-07T05:40:12Z",
  "knowledge_cutoff_utc": "2026-12-07T05:30:00Z",
  "universe": {"name": "SP500_NDX100", "as_of": "2026-12-04", "members": 516},
  "files": [{"name": "metrics.jsonl", "rows": 48211, "sha256": "…"}],
  "calc_runs": [{"formula_version": "ratios.v1", "inputs_digest": "…"}],
  "freshness": {"prices_max_age_days": 1, "fundamentals_stale_symbols": 3},
  "provider_terms": "personal, non-commercial use"
}
```

Validation that QE runs before promotion (fail closed on any miss):

- Every file's SHA-256 matches the manifest, and every row count matches.
- `rsx_version` is known; the schema hash matches the vendored schema.
- No row has `knowledge_ts_utc > knowledge_cutoff_utc`.
- No `value` is a float literal; every null has a `null_reason`.
- Prices cross-check against the QE US lake within a tolerance in returns space, on overlapping symbols (the same method as `download_us_eod.py`).
- The snapshot is no older than the configured staleness limit (proposal: 3 sessions for research, 1 session for any live-path use).

### 4.6 How QE uses RSX

| Use | Path | Risk class |
|---|---|---|
| `qe.ai` fundamental, news and earnings evidence | Implement QE-AI-004 as `qe/ai/tools/fundamentals.py`, reading only the **promoted** RSX lake partition (`lake/fundamentals/market=US/...`), via `ResearchDataAPI` and the existing `Evidence(knowledge_ts, …)` model | Advisory, weight 0 |
| Third-source price check for the US lake | Add RSX `prices_adjusted` as a verifier in the promotion step | Raises the data trust tier |
| Survivorship-aware US universe | Use `universe_membership` intervals to build point-in-time US universes for studies | Research only |
| Earnings blackout filter | Optionally skip buying a name within N days of its earnings date (a pre-registered rule) | Needs a study, then a config change |
| New US factor strategies (quality, value or low-leverage tilts) | A new `qe/strategy/` implementation + pre-registered study + walk-forward + forward gate | Full lifecycle; mind the config-hash hazard (ADR-042) |
| Idea generation | AEI screens enter `qe.ai hypothesize` as **drafts** a human turns into a pre-registered spec | Drafts only |

### 4.7 Reverse flow: QE to AEI

- **US positions only.** A daily `qe` export writes AEI's holdings CSV format (symbol, quantity, as-of date, note `"qe:<book>"`). The owner imports it through AEI's existing preview-then-import flow. AEI's portfolio-risk views then show concentration, beta and drawdown for the US book.
- **NSE positions stay out of AEI.** Its charter excludes Indian exchanges.
- No P&L, orders or broker data enter AEI (its tests assert no broker or account columns).
- The consolidated two-market view lives in QE reporting (§10.5).

---

## 5. Execution design

### 5.1 Automation levels: what "fully automated" should mean here

| Level | Meaning | Fit |
|---|---|---|
| L0 | Research only | AEI today |
| L1 | Engine recommends an order list; the human places orders by hand | US first step, or any market without an API |
| L2 | Engine stages orders; the human approves in one action each session | NSE first live month. Kite's mandatory daily login already makes a natural approval point |
| L3 | Supervised automation: engine places orders inside caps after the daily human login; kill switch, reconciliation and alerts are active | NSE and US target state, after a clean pilot |
| L4 | Unattended, no daily human step | **Not recommended**, and not possible on Kite (manual daily login) |

For monthly end-of-day books, L3 is "fully automated" in every way that matters: about 20 orders a month, placed and reconciled by the engine, with one human login a day.

### 5.2 The missing OMS layer (in `qe`, not v1)

Add `qe/oms/` (name indicative) behind the existing `LiveBroker` construction gate:

- **Order model:** `client_order_id` (deterministic: `QE` + the first 18 hex of SHA-256 over session, book, symbol, side and rebalance date, as in v1 `order_manager.py`), symbol, side, qty, order type (LIMIT by default), limit price, product (CNC for NSE delivery), time in force.
- **State machine:** `NEW → SUBMITTED → ACKED → PARTIAL → FILLED | CANCELLED | REJECTED | EXPIRED`, every transition journaled.
- **Broker protocol:** `submit`, `cancel`, `status`, `open_orders`, `positions`, `cash`, `quote`. One adapter per broker. `PaperBroker` and `SimBroker` implement the same protocol, so paper==sim parity carries over.
- **Idempotent retries:** before any resubmit, look the order up by tag (the v1 pattern in `zerodha_broker.py:339-370`).
- **Rebalance sequencing:** sells first, then buys with **settled** cash only (US T+1 under an LRS cash account; NSE delivery sells release only part of their proceeds the same day). Residual cash stays cash.
- **Pre-trade checks** (in addition to `qe.risk`): symbol whitelist from the universe snapshot (this also closes the US bypass); price band against the latest quote (fail closed on a missing or stale quote, per QE CLAUDE.md); max order value; max orders per session.
- **End-of-day reconciliation:** broker positions and cash compared with journal-derived positions. Any mismatch activates the kill switch for that market and writes a `RECON_MISMATCH` event. Nothing auto-corrects.
- **Drills:** extend `qe drill` with broker reject, partial fill, timeout, disconnect, duplicate submit and reconciliation mismatch, all against fake adapters.

### 5.3 NSE via Zerodha Kite Connect

| Topic | Fact (source) | Design consequence |
|---|---|---|
| SEBI retail-algo framework | SEBI circular of 4 Feb 2025; NSE implementation standards (circular NSE/INVG/67858, May 2025); fully applicable to all brokers from **1 Apr 2026** after two extensions [S1–S4] | Applies to API orders |
| Registration threshold | Self-built algos at or below **10 orders/second** per exchange need no exchange registration and get a generic algo ID through the broker; above that, register through the broker [S3, S4] | A monthly book (~20 orders) is far below the threshold. Throttle well under 10/s anyway |
| Static IP | API order placement, modification and cancellation must come from a **static IP registered with the broker**; one primary and one optional secondary IP [S5, S6] | Needs an always-on host with a fixed IP (§10.1). Reading quotes, positions and websockets does not |
| Plans | **Personal**: free, orders and portfolio, **no market data**. **Connect**: ₹500/month per app, includes market data [S5, S7] | Connect is needed for live quotes (fail closed on missing LTP) |
| Daily login | The access token expires every morning (staff replies say it is flushed around 07:30 IST); a manual login at least once a day is expected; TOTP 2FA required; automating login is not endorsed [S8] | Keep the daily login human. It doubles as the L2/L3 approval moment. **Never automate it** (Selenium or TOTP scripts) |
| Rate limits | 10 orders/s hard limit since Apr 2026; 400/min; ~5,000/day per client; 25 modifications per order (forum-reported; verify in the docs) [S9] | The v1 limiter (`services/shared/zerodha/rate_limiter.py`) is a porting reference |
| Product | CNC for delivery | Fix the v1 MIS default when porting |

### 5.4 US broker for a resident Indian

| Option | Eligibility for a resident Indian | API | Fit |
|---|---|---|---|
| **Robinhood Agentic MCP** (ADR-041 P6a) | **Not eligible**: requires a US address and status (ADR-041 addendum) | MCP into an agentic account | **Ruled out**; by its own clause the addendum reverts to Alpaca |
| **Alpaca (direct)** | **Unconfirmed.** Alpaca's India presence is a GIFT City broker-dealer serving partner apps (Groww, Upstox); a direct individual API account for Indian residents is not documented [S10–S12] | Full REST, paper environment; v1 adapter exists (`alpaca_broker.py`, ALPACA-FIX open) | Cheapest port **if** Alpaca confirms eligibility in writing |
| **IBKR (Interactive Brokers)** | **Accepts Indian residents under LRS**; IBKR Pro; **no margin** for Indian residents [S13–S15] | Web API for individuals via the **Client Portal Gateway** (OAuth 2.0 is not available to individual accounts); TWS API alternative; paper account [S16, S17] | **Recommended default.** Needs a new adapter; the gateway needs a periodic re-authentication, which fits the L3 daily human step |
| GIFT City partner app (Groww, Upstox, Zerodha) | Available [S11, S12] | No public trading API | L1 manual-relay fallback only |

**Recommendation:** ask IBKR and Alpaca in writing to confirm (a) a resident Indian individual can open the account, and (b) API trading is enabled for it. Default to **IBKR**. Record the choice in an ADR-041 addendum ("P6c: IBKR adapter; P6a void"). Start on the IBKR **paper** account.

### 5.5 US constraints imposed by LRS

- **Cash only:** no margin and no shorting [S15, S18]. The engine is already long-only with gross ≤1.0 (`qe/risk.py`); keep it that way for the US.
- **Settlement:** T+1; buy only with settled cash to avoid cash-account violations.
- **The FINRA PDT rule was replaced** by intraday-margin standards. The SEC approved it on 14 Apr 2026, effective 4 Jun 2026, and brokers may phase it in until 20 Oct 2027 [S19, S20]. It is largely moot for a monthly, cash-account book.
- **Idle proceeds:** proceeds may stay abroad if reinvested; otherwise repatriate within 180 days (_verify against the RBI Master Direction_) [S18].

---

## 6. Data and research flow end to end

1. **Close, US.** AEI's Airflow `aei_daily_after_close` ingests prices, fundamentals, earnings and news (quota-governed), computes `calc_run` snapshots, then **writes the RSX snapshot** (new task).
2. **Close, NSE.** QE's cadence refreshes the NSE lake (bhavcopy) with the calendar integrity checks (`qe/data/session_ingest.py`).
3. **Ingest.** `scripts/rsx/ingest_rsx.py` (new) copies the snapshot to `quarantine/rsx/`, validates it (§4.5), cross-checks prices, then **promotes** it to `lake/fundamentals/market=US/...` and records an RSX snapshot id.
4. **Research** (offline, any time). `qe study`, walk-forward and `qe.ai research`/`fuse`/`shadow` read only promoted data, with the contamination rule enforced.
5. **Decide** (rebalance days). `qe paper` or `qe live` runs `Strategy.rebalance` on a point-in-time panel, then `net_targets → size_targets → qe.risk → kill switch → OMS`.
6. **Execute.** The OMS sends orders through the market's adapter (after the human's daily login for Kite and the IBKR gateway).
7. **Reconcile.** At end of day, broker against journal; on a mismatch, kill the market.
8. **Report.** `qe report` per market, a consolidated INR/USD view, and the US holdings CSV for AEI.
9. **Learn.** The post-trade analyst (`qe.ai post-trade`) explains outcomes with RSX evidence. Its findings are **recommendations only**.

---

## 7. Regulation, tax and compliance (resident Indian)

> Research summary, not advice. Several sources conflict; items marked **_verify_** must be confirmed with a chartered accountant (CA) or against primary regulation before any real trade (decision D8).

### 7.1 Indian market (NSE)

- **SEBI and NSE retail-algo rules** apply to API orders from 1 Apr 2026: static IP, broker-level controls, algo-ID tagging, registration only above 10 orders/second for self-built algos (§5.3) [S1–S6].
- **Data:** NSE bhavcopy is public end-of-day data. Kite market data is licensed for your own use under the Connect plan.
- **Taxation of listed equity:** short-term gains (held ≤12 months) at 20%; long-term at 12.5% above the annual exemption. These are the post-July-2024 rates; _verify_ under the Income-tax Act 2025 in force from 1 Apr 2026. **A monthly-rebalanced book realises mostly short-term gains.** Frequent trading can also be classed as business income; _verify_ with a CA.

### 7.2 Funding US trading (LRS)

- **Annual limit:** USD 250,000 per financial year across all LRS purposes [S13, S18].
- **TCS:** nil up to ₹10 lakh a year in aggregate, then 20% on the excess for investment remittances; creditable against income tax (it is a prepayment, not a cost, but it ties up cash) [S21, S22].
- **Not allowed under LRS:** margin, margin calls, leveraged or derivative positions [S18].
- **Reporting:** Schedule FA in the ITR for all foreign assets, reported on a **calendar-year** basis (_verify_ the period for your assessment year) [S23].

### 7.3 US-side tax and estate exposure

- **Dividends:** 25% US withholding with Form W-8BEN (30% without); claim foreign tax credit in India (Form 67, which **may have been replaced by Form 44 under the Income-tax Rules 2026**; _verify_) [S23, S24].
- **Capital gains:** taxed in India. Foreign shares are not listed on an Indian exchange, so the long-term holding period is 24 months: 12.5% long-term, slab rate short-term. Sources conflict, so _verify_ [S23, S24].
- **US estate tax:** applies to US-situs assets (US stocks and US-domiciled ETFs such as SPY, TLT and GLD) of a non-resident alien. Filing threshold USD 60,000; rates up to 40%. Sources disagree on whether the USD 60k is an exemption or a USD 13,000 credit, so _verify_ [S25–S27].
  - **Design consequence:** cap the US book below your comfort line against this exposure, or evaluate Ireland-domiciled UCITS equivalents, which IBKR can trade. That would be a different universe and needs its own study.

### 7.4 Tax drag belongs in the gate

QE's cost model includes every exchange and regulatory fee but **no income tax**. For a resident Indian:

- An NSE monthly book realises mostly short-term gains (20%).
- A US monthly book realises mostly slab-rate gains (up to 30% plus surcharge).
- The null strategy (hold an index) defers tax and gets long-term rates.

A strategy can therefore pass a pre-tax gate and still lose to holding the index after tax.

**Recommendation:** never relax or retro-edit an existing pre-registered gate. For **future** pre-registered gates, add an *after-tax alpha versus buy-and-hold index* metric, computed with a documented tax model (rates as configuration, reviewed by a CA).

### 7.5 Data licences

- **Alpha Vantage:** real-time and 15-minute-delayed US data is for **personal, non-commercial use** on a premium plan with an entitlement step; redistribution needs a separate agreement [S28, S29].
  - A single-owner, self-use ecosystem fits this.
  - **Do not** expose RSX or any derived feed to anyone else.
  - Keep `provider_terms` in the manifest.

---

## 8. Safety architecture

### 8.1 Invariants carried over unchanged

From QE `CLAUDE.md`, ADR-037/039/043:

- Capital protection before trade count before profit.
- Backtesting recommends; a human promotes; AI cannot promote.
- GenAI explains and never trades. `qe.ai` is never imported by the engine and has no order fields.
- paper==sim to 0.00 must be re-proven after every engine change.
- Fail closed: stale lake, config-hash drift, unknown calendar date, snapshot mismatch, missing quote in live.
- Gates are pre-registered and never relaxed.
- Paper and live paths are fully isolated (`PaperBroker` cannot reach a real API).

### 8.2 New ecosystem controls

| Control | Rule |
|---|---|
| RSX freshness gate | Live-path use of any RSX-derived input requires a snapshot ≤1 session old; otherwise skip the rebalance and journal `REBALANCE_SKIPPED(rsx_stale)` |
| RSX version gate | Unknown major `rsx_version` or schema hash means no promotion |
| Per-market live gate | Separate `LiveGateToken` scope per market and book; the US gets its own preconditions (ADR-041 P6) |
| Capital caps | `max_capital_inr` (NSE) and `max_capital_usd` (US) in config, enforced by the OMS before submit, independent of `qe.risk` |
| Order caps | Max orders per session, max order value, price band against the latest quote |
| Whitelist | The order symbol must be in the run's universe snapshot. This closes the US validator bypass |
| Reconciliation | End-of-day broker against journal; a mismatch kills that market until a human clears it |
| Cross-market kill switch | `qe kill activate --market all|NSE|US`; one switch file per market plus a global one |
| Human checkpoints | Daily broker login (Kite, IBKR gateway); monthly review of `qe report`; operator approval file per live config hash |
| Change control | Any adapter, OMS or RSX change means a new config hash, a new paper period and a new operator approval. There is no hot-patching in the money path |

### 8.3 Security

- **Credentials** (Kite API secret, IBKR login, Alpha Vantage key, Anthropic key) live in the OS keychain or AWS Secrets Manager and are read inside the process that needs them. They never go in files, prompts, journals or chats (both repositories' rules).
- **Revoke the exposed Anthropic key now** (QE finding, §3.1).
- **The trading host** has no inbound ports except SSH or SSM, gets OS patches, runs a dedicated non-admin user and has disk encryption. The static IP whitelisted at the broker is an attack-surface fact: protect the host accordingly.
- **AI agents** (Claude Code sessions) must not be able to read broker credentials. Deny rules belong to the owner, as in AEI's open PX-17.

---

## 9. Role of AI in the ecosystem

| Where | What AI does | What AI never does |
|---|---|---|
| AEI assistant and reports | Grounded answers over AEI data, citations enforced, budget-capped | Give advice wording, see holdings via MCP, place orders |
| `qe.ai` agents | Fundamental, news and earnings analysis using RSX evidence; bull/bear/critic synthesis; post-trade lessons; hypothesis drafts | Change weights (weight 0 until a signed forward shadow gate), import into the engine, use pre-cutoff signals as evidence |
| Operator copilot (optional) | A Claude session with **read-only** tools: AEI's MCP (on a backup) plus a read-only QE report reader | Hold any order, broker or kill-switch tool. None will ever be registered |

**The contamination rule matters more as RSX adds history.** An LLM may already "know" what happened to a stock before its training cutoff. Any AI signal dated before cutoff + 90 days is contaminated and never counts as evidence (ADR-043). AI can earn weight only forward, through `configs/qe_ai_shadow_gate.yaml` (incremental IC over 12 months, IR ≥0.5), and only after the owner signs it off.

---

## 10. Infrastructure and operations

### 10.1 Host

The laptop with an iCloud-synced lake is not a production host: it sleeps, iCloud evicts files and creates duplicates, and Kite needs a static IP. Two options:

| Option | Pros | Cons | Indicative cost (_estimate; verify current pricing_) |
|---|---|---|---|
| **EC2 instance in ap-south-1 + Elastic IP** (QE Terraform exists) | Fixed IP, always on, snapshots, Secrets Manager, CloudWatch; close to NSE | Cloud bill; needs hardening; IP is tied to the account | Small ARM instance + EIP + storage: on the order of USD 15–30/month |
| Home mini-PC + ISP static IP | One-off hardware cost; data stays home | Power and network outages; ISP static IP availability; physical security | Hardware once + ISP static-IP fee |

Either way:

- Move `backtest-data/` and `$ECOSYSTEM_ROOT` off iCloud.
- Run AEI's Docker stack and Airflow on the same host (both are loopback-only).
- Run `qe` from a pinned virtualenv with `make qe-*` targets.

### 10.2 Schedule (indicative, India time)

| Time (IST) | Job | Owner |
|---|---|---|
| ~07:35+ | Human: Kite login (token flush ~07:30); IBKR gateway re-auth when due | Owner |
| 08:30 | QE pre-open readiness: lake freshness, RSX freshness, kill switches, gate token validity | QE |
| 09:15–15:30 | NSE rebalance window (rebalance days only): OMS places CNC LIMIT orders, then monitors | QE |
| 16:30 | NSE close: bhavcopy refresh, calendar check, paper/live session, reconciliation, `qe report` | QE |
| ~10:40 (NY 00:10, US winter) | AEI `aei_daily_after_close`, then the RSX snapshot | AEI |
| ~11:00 | QE RSX ingest → validate → promote | QE |
| US rebalance days, US session (19:00/20:00–01:30/02:30 IST, depending on DST) | US OMS via IBKR; reconciliation after the close | QE |

### 10.3 Monitoring and alerting

- AEI has no push by design; keep it that way.
- QE needs a small alert path for kill events, reconciliation mismatches, a missed cadence or a stale RSX. Proposal: one notifier in QE `scripts/` (email or phone push), outside the engine.
- Weekly: an automated ecosystem health report (cadence, gate progress, data freshness, AI spend, costs).

### 10.4 Backups and recovery

- AEI already has backup and restore runbooks (`docs/runbooks/BACKUP_RESTORE.md`).
- QE: back up journals, `backtest-data/paper_book/` state, the kill-switch files, the promoted lake and the RSX snapshots daily, to S3 or a second disk.
- Restore drills come before live.

### 10.5 Consolidated reporting

A QE report shows NSE NAV (INR), US NAV (USD) and the combined INR view. FX comes from one documented daily reference rate, stored with source and timestamp. Show tax-relevant fields as well: realised short-term and long-term gains per market, US dividends and withholding, LRS remitted to date, and TCS paid.

---

## 11. Governance changes (proposed, not executed)

### 11.1 AEI

- **Keep AR-2026-018 intact.** Build the export as a **consumer-neutral "research snapshot export"**: AEI documents a file format and a directory and never names the consumer. This keeps AEI independent, research-only and free of trading wording.
- **New ADR** (next number): "Research snapshot export (files)". It covers the format (RSX v1 schema, vendored), the bind-mounted export directory, the Airflow task, the provider-terms note, fictitious fixtures for tests, and no network push.
- **Owner one-line decision (D1):** confirm the export is in scope. It is closest to the existing holdings CSV and report exports, so it should not need a stop-list AR entry. If the owner sees it as a scope change, record one AR entry.
- **Unchanged:** the charter (no trading, no Indian exchanges) and every import-boundary and broker-name test.

### 11.2 QE

- **ADR-044, "Ecosystem: RSX consumption, OMS layer and per-market live scope"**:
  - RSX quarantine and promotion.
  - `knowledge_ts` rules.
  - RSX snapshot id pinned in journals.
  - The `qe/oms/` design.
  - Per-market tokens, capital caps and the cross-market kill switch.
  - A reverse-flow CSV for US positions only.
- **ADR-041 addendum:** Robinhood P6a void (residency); **P6c IBKR adapter**; Alpaca P6b only if eligibility is confirmed.
- **Gate amendment (future gates only):** an after-tax alpha metric against buy-and-hold (§7.4).
- **Remaining-tasks update:** add the OMS, NYSE calendar, FX, the `feed.py` tz fix, CNC product mapping and the host migration.

---

## 12. Phased roadmap

Every phase ends in something demonstrable and stops at a gate. Sizes are rough engineering estimates: **S** ≈ a few days, **M** ≈ 1–2 weeks, **L** ≈ 3–6 weeks of mostly autonomous engineering plus owner time. ⛔ marks owner-only or stop-list steps.

| Phase | Goal | Main work | Exit gate | Size |
|---|---|---|---|---|
| **P0 Hygiene and decisions** | A healthy base | ⛔ Revoke the exposed key; QE-OPS-001 (refresh the lake, resume the cadence per ADR-040); QE-HYG-001; move the lake off iCloud; add `make qe-*` targets; ⛔ AEI live packs; ⛔ decisions D1–D8; ⛔ broker eligibility letters | ≥3 consecutive clean `qe` paper sessions; lake ≤7 days; key rotated | S–M |
| **P1 RSX v1** | Research data flows | AEI ADR + export command + Airflow task + vendored schema + fictitious fixtures; QE ADR-044 + `scripts/rsx/ingest_rsx.py` + validator + promotion + snapshot ids; contract tests on both sides with the same fixture | 7 consecutive daily snapshots promoted; tampered, stale or unknown-version snapshots rejected in tests | M |
| **P2 Research value** | Use the data | QE-AI-004 fundamentals tool; news and earnings evidence; point-in-time US universe from membership; Alpha Vantage as a third price verifier; **one pre-registered US fundamental-tilt study** (gate written before running) | Study report; recommendation only | M |
| **P3 Execution foundation** | Can trade safely on paper brokers | `qe/oms/` + protocol + state machine + reconciliation; Zerodha adapter (CNC, LIMIT, tags, limiter) tested against a **fake Kite server**; IBKR adapter on the **IBKR paper account**; NYSE calendar; FX; tz fix; US whitelist; extended drills | paper==sim still 0.00; ≥1 month of IBKR-paper sessions reconcile clean; all drills pass | L |
| **P4 NSE live pilot** ⛔ | First real orders | ⛔ Host with static IP; ⛔ Kite Connect app + IP whitelist; NSE Forward Factor Gate **PASS**; M6 ceremony; operator approval file; tiny capital cap; first month at L2, then L3 | ≥3 months: zero reconciliation mismatches, slippage within the model, no unplanned kills | M |
| **P5 US live pilot** ⛔ | US real orders | Only if a US forward gate passes (RPLITE may never pass; then this phase waits for a better strategy); ⛔ IBKR live cash account; LRS remittance; W-8BEN; ⛔ CA review; US cap below the estate-exposure line | Same as P4, in USD | M |
| **P6 Feedback and cockpit** | Close the loop | US holdings CSV into AEI; consolidated INR/USD and tax report; post-trade analyst with RSX evidence; weekly health report | Monthly owner review takes ≤30 minutes | S–M |

P1–P3 can overlap; P4 and P5 cannot start before P3 passes.

### Explicitly not recommended

- Merging the repositories, a shared database, or AEI calling QE (or the reverse) at runtime.
- Reviving v1 Kafka or intraday for either market (ADR-033/034/041).
- Any AI tool that can place, modify or cancel orders, or touch the kill switch.
- Unofficial broker APIs (robin_stocks and similar), automated Kite login, or screen-scraping.
- Derivatives or leverage on the US side (prohibited under LRS) or on the NSE side (not in scope of the current books).
- Turning AEI into a trading UI.

---

## 13. Risks, open questions and unverified items

| # | Item | Status | How to resolve |
|---|---|---|---|
| R1 | No strategy has passed a forward gate | Open | Let the gates run; P0 restores the cadence |
| R2 | Direct Alpaca eligibility for Indian residents | Unverified | Written confirmation (P0) |
| R3 | IBKR API access for an India-onboarded individual account (which entity: IB LLC or IBKR India) | Partly verified (sources disagree on the entity) | Written confirmation (P0) |
| R4 | Indian tax on foreign shares (holding period, rate, Form 67 vs Form 44) | **Sources conflict** | CA review (D8) |
| R5 | US estate tax: USD 60k exemption or USD 13k credit | **Sources conflict** | CA or cross-border adviser |
| R6 | LRS 180-day rule for idle proceeds | Secondary sources only | Read the RBI Master Direction and the OI Rules 2022 |
| R7 | Kite token flush time and daily cap | Forum-reported | Kite Connect docs and Zerodha support |
| R8 | AEI's point-in-time model is design-only | Known | RSX `knowledge_ts` rules (§4.4) bridge it; AEI ADR-035 d5 later |
| R9 | `LAGGED_ESTIMATE` lags (75 and 90 days) are assumptions | Documented assumption | Pre-registered sensitivity study |
| R10 | Survivorship in QE's US mega-caps | Known | Membership intervals from RSX (P2) |
| R11 | `qe/data/feed.py:90` timezone default | Suspected bug, not run | Test plus fix in P3 |
| R12 | Single host is a single point of failure | Design | Backups, restore drill, fail closed (stale means no trade) |

---

## 14. Sources

**Regulation, India**

- [S1] TaxGuru, *SEBI extends algo trading implementation timeline till April 2026*: https://taxguru.in/sebi/sebi-extends-algo-trading-implementation-timeline-april-2026.html
- [S2] Taxscan, *SEBI extends timeline… full implementation from Apr 1, 2026*: https://www.taxscan.in/top-stories/sebi-extends-timeline-for-retail-algo-trading-framework-full-implementation-from-apr-1-2026-1433982
- [S3] Zerodha Z-Connect, *A comprehensive overview of NSE's circular on the new retail algo trading framework*: https://zerodha.com/z-connect/general/a-comprehensive-overview-of-nses-circular-on-the-new-retail-algo-trading-framework
- [S4] Business Standard, *NSE issues retail algo trading rulebook*: https://www.business-standard.com/markets/news/nse-unveils-guidelines-for-retail-algo-trading-effective-august-1-125072301458_1.html
- [S5] Zerodha support, *Kite Connect API FAQs*: https://support.zerodha.com/category/trading-and-markets/general-kite/kite-api/articles/kite-connect-api-faqs
- [S6] Kite Connect forum, *Notes on the NSE circular prescribing operating procedures for API usage*: https://kite.trade/forum/discussion/15350/notes-on-the-nse-circular-prescribing-operating-procedures-for-api-usage
- [S7] TradingQnA, *Kite Connect Personal APIs are now free for personal use*: https://tradingqna.com/t/kite-connect-personal-apis-are-now-made-free-for-personal-use/181620
- [S8] Kite Connect forum, *Handling daily access token refresh*: https://kite.trade/forum/discussion/16226/how-to-keep-the-api-running
- [S9] Kite Connect forum, *Rate limits (10/s, 400/min, 5,000/day)*: https://kite.trade/forum/discussion/comment/52868/

**Brokers, US access from India**

- [S10] Alpaca, *Enters India's GIFT City broker-dealer market (Zincmoney IFSC)*: https://alpaca.markets/blog/alpaca-enters-indias-gift-city-broker-dealer-market-through-zincmoney-ifsc-acquisition/
- [S11] Alpaca, *Groww launches US stocks & ETFs with Alpaca*: https://alpaca.markets/blog/groww-launches-us-stocks-etfs-to-open-global-market-access-for-indian-investors-with-alpaca/
- [S12] Alpaca, *Upstox launches US equities trading with Alpaca*: https://alpaca.markets/blog/upstox-launches-us-equities-trading-through-partnership-with-alpaca/
- [S13] Interactive Brokers, *India FAQs*: https://interactivebrokers.co.uk/en/trading/india-faqs.php
- [S14] Vested, *Interactive Brokers India guide 2026*: https://vested.blog/posts/interactive-brokers-india-guide-2026
- [S15] BrokerChooser, *Is Interactive Brokers available in India?*: https://brokerchooser.com/broker-reviews/interactive-brokers-review/interactive-brokers-india
- [S16] IBKR Web API, *OAuth 2.0 introduction (not available to individual accounts)*: https://www.interactivebrokers.com/docs/web-api/authentication/oauth-2/introduction
- [S17] IBKR Web API, *Trading access for individuals*: https://www.interactivebrokers.com/docs/web-api/trading/getting-started/trading-access-for-individuals

**LRS, US rules and tax**

- [S18] RBI, *Master Direction: Liberalised Remittance Scheme*: https://www.rbi.org.in/scripts/BS_ViewMasDirections.aspx?id=10192
- [S19] E*TRADE, *Pattern Day Trader rule change*: https://us.etrade.com/knowledge/library/margin/pattern-day-trading-rule-change
- [S20] Wikipedia, *Pattern day trader* (secondary summary; primary sources to verify: FINRA Regulatory Notice 26-10 and SEC Release 34-105226): https://en.wikipedia.org/wiki/Pattern_day_trader
- [S21] Business Today, *How the ₹10 lakh TCS threshold works (2026)*: https://www.businesstoday.in/nri/story/investing-in-us-stocks-from-india-how-the-rs10-lakh-tcs-threshold-works-562603-2026-10-21
- [S22] INDmoney, *TCS on foreign remittances*: https://www.indmoney.com/learn/us-stocks/tcs-on-foreign-remittances
- [S23] Zerodha Varsity, *Foreign stocks and taxation*: https://zerodha.com/varsity/chapter/foreign-stocks-and-taxation/
- [S24] Upstox, *Taxation of foreign stocks in India* (Form 44 note): https://upstox.com/learning-center/personal-finance/taxation-of-foreign-stocks-in-india/article-1793/
- [S25] IRS, *Estate tax for nonresidents not citizens of the United States*: https://www.irs.gov/node/71231
- [S26] Paasa, *US estate tax: USD 60,000 exemption vs USD 13,000 credit*: https://paasa.com/blog/us-estate-tax-60000-exemption-13000-credit
- [S27] KPMG, *US assets and US estate tax*: https://kpmg.com/uk/en/insights/tax/tmd-us-assets-and-us-estate-tax.html

**Data licensing**

- [S28] Alpha Vantage, *Regulatory policies on realtime & 15-minute delayed US market data*: https://www.alphavantage.co/realtime_data_policy/
- [S29] Alpha Vantage, *Terms of service*: https://alphavantage.co/terms_of_service

**Repository evidence (main files)**

- QE:
  - `qe/execution.py`, `qe/engine/core.py`, `qe/config.py`, `qe/live_gate.py`, `qe/risk.py`, `qe/killswitch.py`, `qe/costs.py`, `qe/data/feed.py`, `qe/data/lake.py`, `qe/ai/tools/unavailable.py`
  - `memory/decisions.md` (ADR-037 to ADR-043), `docs/strategy/us-equities-pivot-plan.md`, `docs/live-readiness/forward-factor-validation-gate.md`, `docs/architecture/remaining-tasks.md`, `docs/architecture/first-real-fast-research-run-2026-09-30.md`
  - `services/execution_engine/brokers/zerodha_broker.py`, `services/execution_engine/brokers/alpaca_broker.py`, `services/shared/universe/order_validator.py`
- AEI:
  - `CLAUDE.md`, `docs/governance/DEVELOPMENT_MANDATE.md`, `docs/product/PRODUCT_VISION_AND_CHARTER_v1.0.md`
  - ADR-003, ADR-014, ADR-017, ADR-024, ADR-035, ADR-039
  - `src/equity_intel/` (`alpha_vantage.py`, `analytics/`, `holdings.py`, `web/guard.py`, `mcp/`, `ai/`), `compose.yaml`, `airflow/`
