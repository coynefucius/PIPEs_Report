from datetime import date, timedelta

import pytest

from pipereport.listing.cusp import DEFAULT_WEIGHTS, IssuerFacts, Thresholds, compute, count_below, streak_below
from pipereport.prices.interface import Bar


def series(prices, start=date(2026, 8, 3), bid=True):
    out, d = [], start
    for p in prices:
        while d.weekday() >= 5:
            d += timedelta(days=1)
        out.append(Bar(d, p, 100_000, bid=p if bid else None, shares_outstanding=10_000_000))
        d += timedelta(days=1)
    return out


def test_weights_sum_to_100():
    assert sum(DEFAULT_WEIGHTS.values()) == 100


def test_streaks():
    b = series([1.2, 0.9, 0.8, 0.95])
    assert streak_below(b, 1.0) == 3 and count_below(b, 1.0, 30) == 3
    assert streak_below(series([0.10, 0.09]), 0.10, inclusive=True) == 2


def test_healthy_name_scores_zero():
    c = compute(IssuerFacts(series([5.0] * 40), stockholders_equity=50e6), Thresholds(equity_min=2.5e6, value_floor=5e6))
    assert c.score == 0 and not c.labels


def test_distressed_name_breakdown():
    facts = IssuerFacts(series([1.5] * 5 + [0.5] * 35), stockholders_equity=-1e6, nt_filing_recent=True,
                        going_concern=True, cash=1e6, quarterly_operating_burn=2e6, reverse_split_last_12m=True)
    th = Thresholds(equity_min=2.5e6, value_floor=5e6, value_floor_status="stayed", low_price_floor=0.25,
                    low_price_floor_status="approved_not_effective")
    c = compute(facts, th)
    assert c.components["bid_streak"] == 20 and c.components["bid_share_30"] == 10
    assert c.components["equity"] == 15 and c.components["reverse_split"] == 10
    assert c.components["market_value"] == 0          # 0.5 x 10m = 5m: not below the $5m floor
    assert c.components["filing_stress"] == 12        # NT 4 + going concern 4 + runway < 6 months 4; no auditor event
    assert c.indicators["cash_runway_months"] == pytest.approx(1.5)
    assert len(c.labels) == 2 and c.indicators["flag_15_of_30"]
    assert 0 < c.score <= 100
