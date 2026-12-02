import pytest

from pipereport.report.numbers import UnknownMetric, check, render

METRICS = {"pipe.count.q": 142, "pipe.gross.q": 1_234_500_000.0, "pipe.median_discount.q": -0.1234,
           "rd.share.q": 0.41}


def test_clean_prose_passes():
    tpl = ("In Q3 2026 issuers closed {{m:pipe.count.q|int}} PIPEs raising {{m:pipe.gross.q|usd_bn}} "
           "(Figure 3). The median discount to base was {{m:pipe.median_discount.q|pct}}, and registered "
           "directs made up {{m:rd.share.q|pct0}} of deals filed on Form 8-K under Item 3.02 (SPEC §3.4).")
    r = render(tpl, METRICS)
    assert "142 PIPEs raising $1.23bn" in r.text and "-12.3%" in r.text and "41%" in r.text
    assert check(r) == []


def test_hand_typed_number_fails():
    r = render("Issuers closed {{m:pipe.count.q|int}} deals, up 12% from last quarter.", METRICS)
    v = check(r)
    assert [x.token for x in v] == ["12%"]


def test_unknown_or_null_metric_fails_loudly():
    with pytest.raises(UnknownMetric):
        render("{{m:nope}}", METRICS)
    with pytest.raises(ValueError):
        render("{{m:x}}", {"x": None})
    with pytest.raises(ValueError):
        render("bad {{m:pipe.count.q|Pct}} style", METRICS)   # never passes through unrendered
