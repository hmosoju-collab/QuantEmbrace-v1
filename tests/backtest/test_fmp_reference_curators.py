"""Tests for the FMP reference curators (story E12-S2): delisted companies, symbol changes,
the current S&P 500 list, and S&P 500 membership spells reconstructed from the change log.

Offline: LandedResponse objects built in memory; no ingest on disk, no network.

Run:  python -m pytest tests/backtest/test_fmp_reference_curators.py -q
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path
import sys

import pytest

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "services"))

from backtesting.instrument_resolver import InstrumentResolver  # noqa: E402
from backtesting.providers.fmp import curators_reference as cr  # noqa: E402
from backtesting.providers.promote import check_row  # noqa: E402
from backtesting.providers.registry import PromotionRefused  # noqa: E402
from backtesting.providers.validate import LandedResponse  # noqa: E402
from backtesting.reference_tables import INDEX_MEMBERSHIP  # noqa: E402

RETRIEVED = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


def _resp(records: list[dict], dataset: str = cr.SP500_HISTORY, n: int = 0) -> LandedResponse:
    ref = f"quarantine/fmp/dataset={dataset}/ingest_date=2026-12-21#{str(n) * 64}"
    return LandedResponse(request_hash=str(n) * 64, params={}, retrieved_at=RETRIEVED, raw_ref=ref,
                          records=tuple(records))


def _chg(day: str, added: str = "", removed: str = "", reason: str = "") -> dict:
    text = datetime.strptime(day, "%Y-%m-%d").strftime("%B %d, %Y")
    return {"date": day, "dateAdded": text, "addedTicker": added, "removedTicker": removed, "symbol": added or removed,
            "addedSecurity": "", "removedSecurity": "", "reason": reason,
            "changeType": "replacement" if added and removed else "addition" if added else "removal"}


def _recon(changes: list[dict]) -> cr.Reconstruction:
    events, rows, disagree = cr.history_events([_resp(changes)])
    recon = cr.reconstruct(events, rows=rows)
    recon.date_text_disagreements = disagree
    return recon


def _spells(recon: cr.Reconstruction, symbol: str) -> list[tuple]:
    return [(s.effective_from, s.effective_to, s.start_known, s.pairing_ambiguous)
            for s in recon.spells if s.symbol == symbol]


# ── membership spells ────────────────────────────────────────────────────────
def test_a_replacement_opens_one_spell_and_closes_another_the_day_before():
    recon = _recon([_chg("1990-01-02", added="AAA"), _chg("2000-06-15", added="BBB", removed="AAA", reason="merger")])
    assert _spells(recon, "AAA") == [(date(1990, 1, 2), date(2000, 6, 14), True, False)]
    assert _spells(recon, "BBB") == [(date(2000, 6, 15), None, True, False)]
    assert cr.members_on(recon.spells, date(2000, 6, 14)) == {"AAA"}
    assert cr.members_on(recon.spells, date(2000, 6, 15)) == {"BBB"}


def test_leave_and_return_gives_two_spells_with_distinct_keys():
    recon = _recon([_chg("1990-01-02", added="RET"), _chg("1995-03-01", removed="RET"),
                    _chg("2001-07-01", added="RET"), _chg("2010-01-04", removed="RET")])
    assert _spells(recon, "RET") == [(date(1990, 1, 2), date(1995, 2, 28), True, False),
                                     (date(2001, 7, 1), date(2010, 1, 3), True, False)]
    assert cr.members_on(recon.spells, date(1998, 1, 1)) == set()
    rows = cr.membership_rows(recon, None)
    cr.validate_membership(rows)  # (index, raw symbol, effective_from) is unique
    assert [r["change_reason"] for r in rows] == ["added: no reason given | removed: no reason given"] * 2


def test_a_removal_without_an_addition_has_an_unknown_start_at_the_earliest_possible_date():
    recon = _recon([_chg("1957-03-04", added="FIRST"), _chg("1970-05-01", removed="GHOST"),
                    _chg("1980-02-01", removed="GHOST")])
    # the first spell can only have started when the source starts; the second only after the first ended
    assert _spells(recon, "GHOST") == [(date(1957, 3, 4), date(1970, 4, 30), False, False),
                                       (date(1970, 5, 1), date(1980, 1, 31), False, False)]
    rows = {r["effective_from"]: r for r in cr.membership_rows(recon, None) if r["member_symbol_raw"] == "GHOST"}
    assert all(r["change_reason"].startswith(cr.START_UNKNOWN_PREFIX) for r in rows.values())
    assert cr.members_on(recon.spells, date(1960, 1, 1)) == {"FIRST", "GHOST"}
    assert cr.members_on(recon.spells, date(1960, 1, 1), include_unknown_start=False) == {"FIRST"}
    assert cr.summary(recon)["spells_start_unknown"] == 2


def test_an_addition_while_the_ticker_is_open_is_merged_into_the_open_spell_and_mapped():
    # "IK" added in 1957 and again in 1972 with no removal between: a log artifact, one membership
    recon = _recon([_chg("1957-03-04", added="IK"), _chg("1972-01-20", added="IK"), _chg("1993-07-12", removed="IK"),
                    _chg("2000-01-03", added="OK"), _chg("2004-05-03", added="OK")])
    assert _spells(recon, "IK") == [(date(1957, 3, 4), date(1993, 7, 11), True, False)]
    assert _spells(recon, "OK") == [(date(2000, 1, 3), None, True, False)]
    resolver = InstrumentResolver.from_rows([{"instrument_id": "OK_ID", "provider_symbols": {"fmp": "OK"},
                                              "valid_from": None, "valid_to": None}], build_id="t")
    rows = {r["member_symbol_raw"]: r for r in cr.membership_rows(recon, resolver)}
    assert rows["OK"]["instrument_id"] == "OK_ID"
    assert rows["OK"]["change_reason"] == ("DUPLICATE_ADD: added again on 2004-05-03 while open, merged | "
                                           "added: no reason given")
    assert rows["IK"]["change_reason"].startswith(cr.DUPLICATE_ADD_PREFIX)
    assert rows["IK"]["change_reason"].endswith("| removed: no reason given")
    summary = cr.summary(recon, list(rows.values()))
    assert summary["spells_with_duplicate_adds"] == 2 and summary["spells_pairing_ambiguous"] == 0
    assert summary["additions_while_open"] == ["IK added 1972-01-20 while open since 1957-03-04; merged",
                                               "OK added 2004-05-03 while open since 2000-01-03; merged"]
    # a ticker the log really reused: the merged spell closes at the removal; the later holder has no open spell
    reused = _recon([_chg("1957-03-04", added="C"), _chg("1988-05-26", added="C"), _chg("1998-11-12", removed="C")])
    assert _spells(reused, "C") == [(date(1957, 3, 4), date(1998, 11, 11), True, False)]
    cr.validate_membership(cr.membership_rows(reused, None))
    # a merged spell is mapped only if the instrument's dates cover its START: Citigroup (dated from 1977) does not
    # cover Chrysler's 1957 start, so the 1957-1998 "C" spell stays unmapped and is listed
    citi = InstrumentResolver.from_rows([{"instrument_id": "CITI", "provider_symbols": {"fmp": "C"},
                                          "valid_from": date(1977, 1, 3), "valid_to": None,
                                          "validity_precision": "DAY"}], build_id="t")
    rows_c = cr.membership_rows(reused, citi)
    assert [r["instrument_id"] for r in rows_c] == [None]
    assert cr.summary(reused, rows_c)["duplicate_add_spells_unmapped"] == ["C 1957-03-04..1998-11-11"]
    early = InstrumentResolver.from_rows([{"instrument_id": "CHRYSLER", "provider_symbols": {"fmp": "C"},
                                           "valid_from": date(1925, 6, 6), "valid_to": date(1998, 11, 12),
                                           "validity_precision": "DAY"}], build_id="t")
    assert [r["instrument_id"] for r in cr.membership_rows(reused, early)] == ["CHRYSLER"]
    # an OPEN merged spell maps normally even when the instrument's dates start later (the loader guards per date)
    wfc = _recon([_chg("1976-07-01", added="WFC"), _chg("1987-04-23", added="WFC")])
    wells = InstrumentResolver.from_rows([{"instrument_id": "WELLS", "provider_symbols": {"fmp": "WFC"},
                                           "valid_from": date(1980, 3, 17), "valid_to": None,
                                           "validity_precision": "DAY"}], build_id="t")
    rows_w = cr.membership_rows(wfc, wells)
    assert [r["instrument_id"] for r in rows_w] == ["WELLS"]
    assert rows_w[0]["change_reason"].startswith(cr.DUPLICATE_ADD_PREFIX)
    assert cr.summary(wfc, rows_w)["duplicate_add_spells_unmapped"] == []
    # the repeated removal that matches a repeated addition closes nothing and is counted
    twice = _recon([_chg("2020-01-02", added="D"), _chg("2021-01-04", added="D"), _chg("2022-06-17", removed="D"),
                    _chg("2022-06-17", removed="D", added="E")])
    assert _spells(twice, "D") == [(date(2020, 1, 2), date(2022, 6, 16), True, False)]
    assert twice.duplicate_removals == ["D removed again on 2022-06-17"]
    cr.validate_membership(cr.membership_rows(twice, None))


def test_spells_resolve_strictly_closed_on_their_last_day_and_open_on_the_retrieval_date():
    recon = _recon([_chg("1980-01-02", added="AA"), _chg("2016-11-01", removed="AA", added="NEW"),
                    _chg("2017-01-03", added="AA")])
    resolver = InstrumentResolver.from_rows([
        {"instrument_id": "OLD_ALCOA", "provider_symbols": {"fmp": "AA"}, "valid_from": date(1980, 1, 2),
         "valid_to": date(2016, 10, 31), "validity_precision": "DAY"},
        {"instrument_id": "NEW_ALCOA", "provider_symbols": {"fmp": "AA"}, "valid_from": date(2016, 11, 1),
         "valid_to": None, "validity_precision": "DAY"},
        # a lake row: valid from its first lake year; strict resolution does not stretch it backwards
        {"instrument_id": "LAKE_NEW", "provider_symbols": {"fmp": "NEW"}, "valid_from": date(2018, 1, 1),
         "valid_to": None, "validity_precision": "YEAR"},
    ], build_id="t")
    rows = {(r["member_symbol_raw"], r["effective_from"]): r["instrument_id"] for r in cr.membership_rows(recon, resolver)}
    assert rows[("AA", date(1980, 1, 2))] == "OLD_ALCOA"  # resolved on 2016-10-31
    assert rows[("AA", date(2017, 1, 3))] == "NEW_ALCOA"  # open: resolved on the retrieval date
    assert rows[("NEW", date(2016, 11, 1))] == "LAKE_NEW"  # open, 2026-12-21 is inside the lake row


def test_curated_rows_fit_the_index_membership_schema_and_the_table_path_names_the_dataset():
    resolver = InstrumentResolver.from_rows([], build_id="b123")
    curator = cr.curators(resolver)[cr.SP500_HISTORY]
    assert curator.table == "reference/index_membership/dataset=sp500_constituent_history"
    assert curator.version == "4+resolver=2+instruments=b123" and curator.schema_version == INDEX_MEMBERSHIP.schema_version
    files = curator.curate([_resp([_chg("1990-01-02", added="AAA"), _chg("1991-01-02", removed="AAA")])])
    (rows,) = files.values()
    columns = {c.name: c for c in curator.all_columns()}
    for row in rows:
        check_row(columns, row | {"provider": "fmp", "provider_dataset": cr.SP500_HISTORY, "schema_version": 1}, "t")
    assert rows[0]["index_id"] == "SP500" and rows[0]["announced_date"] is None and rows[0]["instrument_id"] is None


def test_the_text_date_is_reported_when_it_disagrees_and_the_iso_date_is_used():
    bad = _chg("2003-07-17", added="XX") | {"dateAdded": "July 7, 2003"}
    recon = _recon([bad])
    assert _spells(recon, "XX")[0][0] == date(2003, 7, 17)
    assert recon.date_text_disagreements == ["2003-07-17: dateAdded 'July 7, 2003'"]


def test_a_change_without_tickers_or_with_a_bad_date_refuses_the_build():
    with pytest.raises(PromotionRefused, match="neither an added nor a removed"):
        cr.history_events([_resp([_chg("2000-01-03")])])
    with pytest.raises(PromotionRefused, match="not a date"):
        cr.history_events([_resp([_chg("2000-01-03", added="X") | {"date": "2000/01/03"}])])


def test_cross_check_compares_open_spells_with_the_current_list():
    recon = _recon([_chg("1990-01-02", added="KEEP"), _chg("1995-01-02", added="BK"), _chg("1999-01-04", added="GONE"),
                    _chg("2005-01-03", removed="GONE")])
    check = cr.cross_check(recon, ["KEEP", "BNY"])  # BK was renamed BNY; the log still says BK
    assert check["in_both"] == 1 and check["current_but_not_open"] == ["BNY"] and check["open_but_not_current"] == ["BK"]


# ── provider views ───────────────────────────────────────────────────────────
def _delisted(symbol: str, delisted: str, ipo: str | None = "2000-01-03", name: str = "Co", exchange: str = "NYSE"):
    return {"symbol": symbol, "companyName": name, "exchange": exchange, "ipoDate": ipo, "delistedDate": delisted}


def test_delisted_repeats_collapse_reuse_keeps_both_holders_and_a_conflict_refuses():
    first = _resp([_delisted("OLD", "2010-05-03"), _delisted("REU", "2005-01-03", ipo="1990-01-02")], cr.DELISTED, 1)
    again = _resp([_delisted("OLD", "2010-05-03"), _delisted("REU", "2021-06-01", ipo="2012-01-03", name="Other"),
                   _delisted("BAD", "2020-01-02", ipo="not a date")], cr.DELISTED, 2)
    rows = cr.curate_delisted([first, again])[cr.DATA_FILE]
    assert [(r["fmp_symbol"], r["delisted_date"]) for r in rows] == [
        ("BAD", date(2020, 1, 2)), ("OLD", date(2010, 5, 3)), ("REU", date(2005, 1, 3)), ("REU", date(2021, 6, 1))]
    assert rows[0]["ipo_date"] is None and rows[1]["raw_ref"] == first.raw_ref
    conflict = _resp([_delisted("OLD", "2010-05-03", name="Someone Else")], cr.DELISTED, 3)
    with pytest.raises(PromotionRefused, match=r"two different records for \(fmp_symbol=OLD"):
        cr.curate_delisted([first, conflict])
    with pytest.raises(PromotionRefused, match="delistedDate"):
        cr.curate_delisted([_resp([_delisted("X", "")], cr.DELISTED)])


def test_symbol_changes_and_the_current_list_are_stored_as_given_in_our_names():
    changes = cr.curate_symbol_changes([_resp([
        {"date": "2025-11-11", "oldSymbol": "FI", "newSymbol": "FISV", "companyName": "Fiserv"},
        {"date": "2023-06-07", "oldSymbol": "FISV", "newSymbol": "FI", "companyName": "Fiserv"},
        {"date": "2023-06-07", "oldSymbol": "FISV", "newSymbol": "FI", "companyName": "Fiserv"},
    ], cr.SYMBOL_CHANGES)])[cr.DATA_FILE]
    assert [(r["change_date"], r["old_symbol"], r["new_symbol"]) for r in changes] == [
        (date(2023, 6, 7), "FISV", "FI"), (date(2025, 11, 11), "FI", "FISV")]
    current = cr.curate_sp500_current([_resp([{"symbol": "LNG", "name": "Cheniere", "dateFirstAdded": "2026-12-21",
                                               "cik": "0000003570", "sector": "Energy"}], cr.SP500_CURRENT)])
    assert current[cr.DATA_FILE][0] | {"raw_ref": None, "retrieved_at": None} == {
        "fmp_symbol": "LNG", "company_name": "Cheniere", "date_first_added": date(2026, 12, 21), "cik": "0000003570",
        "raw_ref": None, "retrieved_at": None}


def test_curators_registers_four_datasets_and_only_membership_names_the_instrument_build():
    found = cr.curators(InstrumentResolver.from_rows([], build_id="zz"))
    assert set(found) == {cr.DELISTED, cr.SYMBOL_CHANGES, cr.SP500_CURRENT, cr.SP500_HISTORY}
    for curator in found.values():
        curator.check()
    assert [c.version for d, c in sorted(found.items())] == ["1", "1", "4+resolver=2+instruments=zz", "1"]
