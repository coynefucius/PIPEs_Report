"""Schema checks for reference/listing_rules.json (SPEC §11.2): every rule is cited, quoted and dated."""

import json
import re
from datetime import date
from pathlib import Path

import pytest

PATH = Path(__file__).resolve().parents[1] / "reference" / "listing_rules.json"
KEYS = ["rule_id", "exchange", "tiers", "category", "metric", "operator", "threshold", "unit", "measurement",
        "alternatives", "compliance_period", "consequence", "status", "effective_from", "citation", "source_url",
        "supporting_quote", "retrieved_at", "notes"]
RULES = json.loads(PATH.read_text(encoding="utf-8"))


def test_unique_ids_and_exact_keys():
    ids = [r["rule_id"] for r in RULES]
    assert len(ids) == len(set(ids))
    for r in RULES:
        assert list(r) == KEYS, r["rule_id"]


@pytest.mark.parametrize("r", RULES, ids=lambda r: r["rule_id"])
def test_rule_fields(r):
    assert re.fullmatch(r"[a-z0-9-]+", r["rule_id"])
    assert r["exchange"] in {"nasdaq", "nyse", "nyse_american"}
    assert r["tiers"] and all(isinstance(t, str) for t in r["tiers"])
    assert r["category"] in {"price", "value", "distribution", "filing", "governance", "qualitative", "spac", "procedure"}
    assert r["operator"] in {"<", "<=", ">=", None}
    assert r["unit"] in {"USD", "shares", "holders", "days", None}
    assert r["threshold"] is None or isinstance(r["threshold"], (int, float))
    assert r["status"] in {"effective", "approved_not_effective", "stayed", "proposed"}
    if r["effective_from"] is not None:
        date.fromisoformat(r["effective_from"])
    if r["status"] == "approved_not_effective":
        assert r["effective_from"] and date.fromisoformat(r["effective_from"]) > date.fromisoformat(r["retrieved_at"])
    assert r["citation"] and r["source_url"].startswith("https://")
    assert 0 < len(r["supporting_quote"].split()) <= 50
    assert r["retrieved_at"] == "2026-12-02"
    if r["threshold"] is None:
        assert "null" in r["notes"] or r["category"] in {"qualitative"}, "null threshold needs a reason in notes"


def test_nasdaq_rows_never_claim_sec_gov_source():
    assert not any("sec.gov" in r["source_url"] for r in RULES)
