# FMP promotion into the lake — 2026-12-22 (real run)

Approved by Hari Mosoju (registry entries written by Claude at the operator's explicit instruction). `eod_full` was refused as
intended (gate FAIL, no entry). All 20 lake builds verify; all 16 new snapshots verify; the 10 older snapshots that
fail are the ones E03-S1 reported before this run.

## Run report

- Data root: `/Users/harimosoju/Documents/Claude/Projects/QuantEmbrace/QuantEmbrace - A Hedge Level Algo Trading System/backtest-data`
- Registry: `/Users/harimosoju/Documents/Claude/Projects/QuantEmbrace/QuantEmbrace - A Hedge Level Algo Trading System/governance/providers/fmp-datasets.toml`
- Base instrument master: `b282c18839900634`; symbols in step 4 mapped with `eb4f63ce5c8022df`
- 2026-12-22T21:29:54+00:00 → 2026-12-22T21:32:31+00:00

| step | dataset | outcome | build | rows | detail |
|---|---|---|---|---|---|
| reference | delisted_companies | promoted | 1cf254e61d7ded37 | 17224 | lake/reference/fmp_delisted |
| reference | symbol_changes | promoted | 1d00186ae3b82c5a | 5704 | lake/reference/fmp_symbol_changes |
| reference | sp500_constituent | promoted | b1d781bd3c58f540 | 503 | lake/reference/fmp_sp500_current |
| reference | sp500_constituent_history | promoted | 6764a332f0def170 | 1773 | lake/reference/index_membership/dataset=sp500_constituent_history |
| remap | sp500_constituent_history | promoted | 46d7f051d269d2d6 | 1773 | lake/reference/index_membership/dataset=sp500_constituent_history |
| data | dividends | promoted | 7076e93aa5bfad12 | 82823 | lake/reference/corporate_actions/dataset=dividends |
| data | dividends_in | promoted | d39c2fc187fafff4 | 23865 | lake/reference/corporate_actions/dataset=dividends_in |
| data | earnings | promoted | af11579984390276 | 101641 | lake/reference/earnings_events/dataset=earnings |
| data | splits | promoted | 55043de5bec7befe | 2529 | lake/reference/corporate_actions/dataset=splits |
| data | splits_in | promoted | f78a0d15bb6d2eae | 1798 | lake/reference/corporate_actions/dataset=splits_in |
| data | balance_sheet_statement | promoted | 04c6bfa65b6e4e01 | 127612 | lake/fundamentals/dataset=balance_sheet_statement |
| data | balance_sheet_statement_in | promoted | ad789e24f19a9ab8 | 27859 | lake/fundamentals/dataset=balance_sheet_statement_in |
| data | cash_flow_statement | promoted | d71704886687e0ef | 124922 | lake/fundamentals/dataset=cash_flow_statement |
| data | cash_flow_statement_in | promoted | e0f8f88195ce0e09 | 37886 | lake/fundamentals/dataset=cash_flow_statement_in |
| data | income_statement | promoted | 38589d0e972f2ac4 | 132836 | lake/fundamentals/dataset=income_statement |
| data | income_statement_bulk | not fetched |  |  |  |
| data | income_statement_in | promoted | 42dfd3e387395f18 | 29381 | lake/fundamentals/dataset=income_statement_in |
| data | eod_full | refused |  |  | PromotionRefused: dataset 'eod_full' has no registry entry; it is not approved |

**US instrument extension:** built eb4f63ce5c8022df 5365 

| snapshot of | build | snapshot id |
|---|---|---|
| delisted_companies | 1cf254e61d7ded37 | ds-966ef473816cd054 |
| symbol_changes | 1d00186ae3b82c5a | ds-94bdb730aa222d43 |
| sp500_constituent | b1d781bd3c58f540 | ds-94c31031b65627c3 |
| sp500_constituent_history | 46d7f051d269d2d6 | ds-97c6964510bfb55c |
| dividends | 7076e93aa5bfad12 | ds-f906000d006f6d0b |
| dividends_in | d39c2fc187fafff4 | ds-25f1dfb639c8dfbf |
| earnings | af11579984390276 | ds-f326cb157a907dec |
| splits | 55043de5bec7befe | ds-d30c70df357dc4c9 |
| splits_in | f78a0d15bb6d2eae | ds-88d991955395374d |
| balance_sheet_statement | 04c6bfa65b6e4e01 | ds-d2b5ec9be97faf00 |
| balance_sheet_statement_in | ad789e24f19a9ab8 | ds-02b07d34e57eba2d |
| cash_flow_statement | d71704886687e0ef | ds-5904b085929a7d5f |
| cash_flow_statement_in | e0f8f88195ce0e09 | ds-76da61cfb2f7324d |
| income_statement | 38589d0e972f2ac4 | ds-57ab6e9421cd03e2 |
| income_statement_in | 42dfd3e387395f18 | ds-cd67d250cdab186b |
| instruments (US extension) | eb4f63ce5c8022df | ds-13f2a1f589b6b9e1 |
