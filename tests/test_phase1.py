import json
from datetime import date

from pipereport.discovery import candidates
from pipereport.discovery.candidates import FilingSignals, financing_rule
from pipereport.discovery.index_sweep import add_hit, weekdays
from pipereport.discovery.recall import in_benchmark, norm_name, run as recall_run
from pipereport.discovery.universe import listing_bucket, parse_nasdaq_listed, parse_other_listed
from pipereport.storage import db
from pipereport.vendors.privateraise import latest_placements, load_records, normalize, parse_mmddyy

NASDAQ_TXT = ("Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares\n"
              "TSTA|Test A Common|S|N|D|100|N|N\nZZZZ|Test Issue|S|Y|N|100|N|N\nFile Creation Time: x|||||||\n")
OTHER_TXT = ("ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol\n"
             "TSTB|Test B Common|A|TSTB|N|100|N|TSTB\n")


def test_symbol_directory_and_bucket():
    rows = {r.symbol: r for r in parse_nasdaq_listed(NASDAQ_TXT) + parse_other_listed(OTHER_TXT)}
    assert rows["TSTA"].financial_status == "D" and rows["TSTA"].market_category == "S"
    assert rows["TSTB"].bucket == "nyse_american"
    # EDGAR says "NYSE" for NYSE American issuers; the symbol directory corrects it
    assert listing_bucket(["NYSE"], ["TSTB"], rows) == "nyse_american"
    assert listing_bucket(["Nasdaq"], ["NOPE"], rows) == "nasdaq"
    assert listing_bucket(["OTC"], ["X"], {}) == "otc"
    assert listing_bucket([], [], {}) == "none"


def test_weekdays():
    assert [d.day for d in weekdays(date(2026, 10, 1), date(2026, 10, 6))] == [1, 2, 5, 6]


def test_financing_rules():
    def fs(form, *signals, cik=1):
        return FilingSignals("a", cik, form, date(2026, 10, 1), set(signals))
    assert financing_rule(fs("8-K", "item:3.02"), set()) == "R1"
    assert financing_rule(fs("8-K", "item:1.01"), set()) is None
    assert financing_rule(fs("8-K", "item:1.01", "phrase:pre-funded warrants"), set()) == "R2"
    assert financing_rule(fs("424B5"), set()) == "R3"
    assert financing_rule(fs("424B5", cik=9), {9}) is None  # structured-note program
    assert financing_rule(fs("424B3"), set()) is None
    assert financing_rule(fs("424B3", "phrase:equity purchase agreement"), set()) == "R4"
    assert financing_rule(fs("6-K", "party:yorkville"), set()) == "R7"
    assert financing_rule(fs("SC 13G", "party:armistice"), set()) == "R8"
    assert financing_rule(fs("10-Q", "phrase:private placement"), set()) is None


def _seed(con):
    con.execute("INSERT INTO issuers (cik, name, tickers, listing_bucket, is_blank_check) VALUES "
                "(1, 'TEST ISSUER ONE INC', ['TSTA'], 'nasdaq', false), (2, 'PRIVATE FUND LP', [], 'none', false)")
    for acc, cik, form, d, sigs in [
        ("0000000001-26-000001", 1, "8-K", date(2026, 10, 5), ["item:1.01", "item:3.02"]),
        ("0000000001-26-000002", 1, "424B5", date(2026, 10, 6), []),
        ("0000000001-26-000009", 1, "8-K", date(2026, 12, 1), ["item:3.02"]),
        ("0000000002-26-000001", 2, "8-K", date(2026, 10, 5), ["item:3.02"]),
    ]:
        db.upsert_filing(con, accession=acc, cik=cik, form=form, filed_at=d, discovered_via="daily_index")
        for s in sigs:
            add_hit(con, acc, "items", s, cik, form, d)


def test_candidates_cluster_and_scope(tmp_path):
    con = db.connect(tmp_path / "t.duckdb")
    _seed(con)
    counts = candidates.build(con, date(2026, 9, 1), date(2026, 12, 31))
    assert counts["out_of_scope_issuer"] == 1   # the unlisted fund
    rows = con.execute("SELECT cik, accessions, strength FROM deal_candidates ORDER BY first_filed").fetchall()
    assert rows[0] == (1, ["0000000001-26-000001", "0000000001-26-000002"], "strong")  # clustered
    assert len(rows) == 2  # December filing is its own candidate


def _vendor_line(**kw):
    rec = {"vendor": "privateraise", "email_date": "2026-10-09", "gmail_message_id": "m1", "section": "NEW",
           "issuer_name": "Test Issuer One, Inc.", "ticker": "TSTA", "exchange": "NASDAQ-CM",
           "announce_date": None, "close_date": None, "security_type": "Common Stock",
           "deal_type": "PIPE (Registered Direct)", "amount_usd": 5000000, "placement_agents": ["Agent X"],
           "legal_counsel": [], "privateraise_id": "111",
           "raw_fields": {"Closing/Announced Date": "10/06/26", "Placement Status": "Closed"}}
    rec.update(kw)
    return rec


def test_vendor_normalize_and_dedup():
    r = normalize(_vendor_line())
    assert r.close_date == date(2026, 10, 6) and r.announce_date is None and r.vendor_deal_key == "pr:111"
    r2 = normalize(_vendor_line(raw_fields={"Closing/Announced Date": "10/02/26",
                                            "Placement Status": "Definitive Agreement"}))
    assert r2.announce_date == date(2026, 10, 2)
    assert parse_mmddyy("09/30/26") == date(2026, 9, 30)
    assert norm_name("Test Issuer One, Inc.") == norm_name("TEST ISSUER ONE INC")


def test_recall_end_to_end(tmp_path):
    con = db.connect(tmp_path / "t.duckdb")
    _seed(con)
    candidates.build(con, date(2026, 9, 1), date(2026, 12, 31))
    folder = tmp_path / "pd"
    folder.mkdir()
    lines = [
        _vendor_line(),  # found: 8-K on 10/05 within window of 10/06 closing
        _vendor_line(email_date="2026-10-12", section="UPDATED", gmail_message_id="m2"),  # same placement, later issue
        _vendor_line(privateraise_id="222", ticker="NOPE", issuer_name="Unknown Co"),     # cannot resolve
        _vendor_line(privateraise_id="333", raw_fields={"Closing/Announced Date": "10/07/26",
                                                        "Placement Status": "Cancelled"}),  # excluded
        _vendor_line(privateraise_id="444", exchange="TSXV"),                               # excluded
    ]
    (folder / "records_x.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    assert len(latest_placements(load_records(folder))) == 4
    res = recall_run(con, folder, date(2026, 10, 1), date(2026, 10, 31))
    assert (res.matched, res.benchmark) == (1, 2)
    assert res.excluded == {"cancelled": 1, "non_us_exchange": 1}
    assert res.misses_by_reason == {"issuer_not_resolved_to_cik": 1}
    assert con.execute("SELECT count(*) FROM gap_queue").fetchone()[0] == 1
