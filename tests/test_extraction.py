import json

import pytest

from pipereport.extraction.catalog import NULL_REASONS, PRIMARY_TYPES, fields_for, json_schema
from pipereport.extraction.validate import publishable, validate, warrant_coverage
from pipereport.storage import db


def test_every_type_has_a_valid_schema():
    for t in PRIMARY_TYPES:
        s = json_schema(t)
        json.dumps(s)
        assert "announcement_date" in s["properties"] and s["required"] == list(s["properties"])
        assert not any(f.derived for f in fields_for(t))  # derived fields are never asked of the model
        q = s["properties"]["announcement_date"]["properties"]
        assert set(q["null_reason"]["enum"]) == set(NULL_REASONS) | {None}
    assert "vwap_session_definition" in json_schema("A")["properties"]   # SPEC §12.3 23/5 fields
    with pytest.raises(KeyError):
        json_schema("Z")


def deal(**kw):
    base = {"gross_proceeds_usd": 2_699_950, "price_per_share": 1.8, "common_shares": 1_000_000,
            "prefunded_warrants": 500_000, "prefunded_exercise_price": 0.0001,
            "warrant_legs": [{"series": "A", "shares": 1_500_000}, {"series": "B", "shares": 1_500_000},
                             {"series": "Placement agent", "shares": 105_000}],
            "total_warrant_coverage_pct": 200.0, "agent_cash_fee_pct": 7.0, "agent_cash_fee_usd": 188_996.5,
            "announcement_date": "2026-10-05", "closing_date": "2026-10-07"}
    base.update(kw)
    return base


def test_clean_deal_passes():
    assert validate(deal()) == []
    assert warrant_coverage(deal()) == pytest.approx(200.0)


def test_each_rule_fires():
    rules = lambda ex, **k: {i.rule for i in validate(ex, **k)}  # noqa: E731
    assert rules(deal(gross_proceeds_usd=3_000_000)) == {"gross_reconciles", "fee_reconciles"}  # fee % now off too
    assert rules(deal(total_warrant_coverage_pct=100.0)) == {"coverage_recomputes"}
    assert rules(deal(agent_cash_fee_usd=100_000)) == {"fee_reconciles"}
    assert rules(deal(closing_date="2026-10-01")) == {"date_order"}
    assert rules({"conversion_price_fixed": 0.5}, base_price=1.0) == {"conversion_below_base_flags"}
    assert rules({"conversion_price_fixed": 0.5, "conversion_discount_pct": 20}, base_price=1.0) == set()
    assert rules({"exchange_cap_shares": 1_000_000}, shares_outstanding_pre=10_000_000) == {"exchange_cap_consistent"}
    assert rules({"exchange_cap_shares": 1_999_000}, shares_outstanding_pre=10_000_000) == set()


def test_extracted_object_form_is_accepted():
    ex = {k: {"value": x, "quote": "q", "document": "d.htm", "confidence": 0.9, "null_reason": None}
          for k, x in deal().items()}
    assert validate(ex) == []


def test_publishability_gate():
    ok = {"source_type": "edgar", "accession": "0000000001-26-000001", "document": "ex10-1.htm",
          "value": 1.8, "quote": "$1.80 per share"}
    assert publishable(ok)[0]
    assert not publishable({**ok, "quote": None})[0]
    assert not publishable({**ok, "accession": None})[0]
    assert not publishable({"source_type": "vendor", "value": 1.8})[0]   # vendor values never publish
    assert publishable({"source_type": "derived", "derived_from": ["t1", "t2"]})[0]
    assert publishable({"source_type": "edgar", "accession": "a", "document": "d", "value": None,
                        "null_reason": "not_disclosed"})[0]


def test_phase2_tables_exist(tmp_path):
    con = db.connect(tmp_path / "t.duckdb")
    names = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
    assert {"deals", "legs", "terms", "deal_events", "deal_parties", "review_queue", "restatements"} <= names
