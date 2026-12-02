import math
from datetime import date, datetime, timedelta

import pytest

from pipereport.metrics.cost import WarrantLeg, dilution, effective_discount, market_cap_bucket
from pipereport.metrics.options import bs_call, realized_vol
from pipereport.metrics.pricing import base_price, classify_session, discount
from pipereport.metrics.rates import Curve, bey_to_continuous, fred_csv_to_curve_csv
from pipereport.metrics.returns import post_deal_returns
from pipereport.prices.interface import Bar, CsvPriceSource

D = date(2026, 10, 15)  # Thursday


def bars(closes, start=date(2026, 10, 5), volume=100_000):
    """Consecutive weekday bars from `start` with the given closes (None = no trade)."""
    out, d = [], start
    for c in closes:
        while d.weekday() >= 5:
            d += timedelta(days=1)
        out.append(Bar(d, c, 0 if c is None else volume))
        d += timedelta(days=1)
    return out


SERIES = bars([2.00, 2.10, 2.05, 2.20, 2.15, 2.30, 2.25, 2.40, 2.35])  # Oct 5..15


def test_session_classification():
    assert classify_session(datetime(2026, 10, 15, 8, 0)) == "pre_market"
    assert classify_session(datetime(2026, 10, 15, 9, 30)) == "intraday"
    assert classify_session(datetime(2026, 10, 15, 16, 5)) == "after_close"
    assert classify_session(D) == "unknown"


def test_base_price_premarket_uses_prior_three_closes():
    bp = base_price(SERIES, datetime(2026, 10, 15, 7, 0))
    assert [d for d, _ in bp.closes] == [date(2026, 10, 12), date(2026, 10, 13), date(2026, 10, 14)]
    assert bp.value == pytest.approx(2.30)
    assert not bp.flags


def test_base_price_after_close_includes_same_day():
    bp = base_price(SERIES, datetime(2026, 10, 15, 17, 0))
    assert bp.closes[-1][0] == D and bp.value == pytest.approx(2.35)


def test_base_price_unknown_time_is_conservative_and_flagged():
    bp = base_price(SERIES, D)
    assert bp.closes[-1][0] == date(2026, 10, 14) and "announcement_time_unknown" in bp.flags


def test_base_price_skips_untraded_days_and_flags_thin_history():
    s = bars([2.0, None, None, 2.1, None, 2.2, None])
    bp = base_price(s, datetime(2026, 10, 14, 8, 0))  # Oct 14 is the last bar
    assert [c for _, c in bp.closes] == [2.0, 2.1, 2.2]
    bp2 = base_price(bars([None, None, 2.0]), datetime(2026, 10, 8, 8, 0))
    assert bp2.value is None or any(f.startswith("fewer_than") for f in bp2.flags)


def test_base_price_flags_dispersion_and_low_volume_spike():
    s = bars([1.0] * 20 + [1.0, 1.0, 1.6])
    s[-1] = Bar(s[-1].day, 1.6, 1_000)  # +60% on 1% of normal volume
    bp = base_price(s, datetime.combine(s[-1].day + timedelta(days=3), datetime.min.time()).replace(hour=8))
    assert "close_dispersion" in bp.flags
    assert any(f.startswith("extreme_move_low_volume") for f in bp.flags)


def test_discount():
    assert discount(1.80, 2.00) == pytest.approx(-0.10)
    with pytest.raises(ValueError):
        discount(1.0, 0)


def test_black_scholes_textbook_value():
    assert bs_call(100, 100, 1.0, 0.05, 0.20) == pytest.approx(10.4506, abs=1e-4)
    assert bs_call(2.0, 0.0001, 5, 0.04, 1.0) == pytest.approx(2.0, abs=1e-3)  # pre-funded ~ share
    assert bs_call(2.0, 0.0, 5, 0.04, 1.0) == 2.0
    assert bs_call(2.0, 3.0, 0, 0.04, 1.0) == 0.0


def test_realized_vol():
    closes = [10.0]
    for i in range(60):
        closes.append(closes[-1] * math.exp(0.01 if i % 2 == 0 else -0.01))
    s = bars(closes, start=date(2026, 6, 1))
    v = realized_vol(s, s[-1].day, window=60)
    expected = math.sqrt(sum((r - 0) ** 2 for r in [0.01, -0.01] * 30) / 59 * 252)
    assert v.value == pytest.approx(expected, rel=1e-6) and v.observations == 60
    assert realized_vol(s, s[-1].day, window=60, cap=0.05).capped


def test_rates():
    assert bey_to_continuous(5.0) == pytest.approx(2 * math.log(1.025))
    c = Curve({date(2026, 10, 14): {1.0: 4.0, 2.0: 5.0, 5.0: 6.0}})
    assert c.rate(date(2026, 10, 15), 1.5) == pytest.approx(bey_to_continuous(4.5))   # uses prior day's curve
    assert c.rate(date(2026, 10, 15), 0.1) == pytest.approx(bey_to_continuous(4.0))   # flat below
    assert c.rate(date(2026, 10, 15), 30) == pytest.approx(bey_to_continuous(6.0))    # flat above
    with pytest.raises(LookupError):
        c.rate(date(2026, 1, 1), 1)


def test_fred_conversion(tmp_path):
    text = "observation_date,DGS1,DGS5\n2026-10-14,4.00,6.00\n2026-10-15,.,6.10\n"
    n = fred_csv_to_curve_csv(text, tmp_path / "c.csv")
    assert n == 3
    c = Curve.from_csv(tmp_path / "c.csv")
    assert c.curve_on(date(2026, 10, 15))[1] == {5.0: 6.10}


def test_effective_discount_no_warrants():
    r = effective_discount(base_price=2.0, offer_price=1.8, common_shares=1_000_000, cash_fee_pct=0.07,
                           vol=1.0, rate_for_years=lambda y: 0.04)
    assert (r.market_value, r.gross_proceeds) == (2_000_000, 1_800_000)
    assert r.total_cost_usd == pytest.approx(200_000 + 126_000)
    assert r.effective_discount == pytest.approx(0.163)


def test_effective_discount_with_prefunded_and_warrants():
    inv = [WarrantLeg(1_500_000, 1.8, 5.0, has_reset=True)]
    agt = [WarrantLeg(105_000, 2.25, 5.0)]
    r = effective_discount(base_price=2.0, offer_price=1.8, common_shares=1_000_000, prefunded_shares=500_000,
                           prefunded_exercise=0.0001, investor_warrants=inv, agent_warrants=agt,
                           cash_fee_pct=0.07, other_fees_usd=50_000, vol=1.0, rate_for_years=lambda y: 0.04)
    assert r.gross_proceeds == pytest.approx(1.8 * 1_000_000 + 1.7999 * 500_000)
    assert r.investor_warrant_value_usd == pytest.approx(1_500_000 * bs_call(2.0, 1.8, 5, 0.04, 1.0))
    assert r.agent_warrant_value_usd == pytest.approx(105_000 * bs_call(2.0, 2.25, 5, 0.04, 1.0))
    assert sum(r.components_pct.values()) == pytest.approx(r.effective_discount)
    assert "understated_by_reset_features" in r.flags


def test_dilution_and_buckets():
    d = dilution(pre_deal_outstanding=10_000_000, issued_common=1_000_000, prefunded=500_000,
                 warrant_shares=1_500_000)
    assert (d.issued_pct, d.issuable_pct, d.total_pct) == pytest.approx((0.10, 0.20, 0.30))
    assert d.fully_diluted_pct == pytest.approx(3 / 13)
    b = {"nano": [0, 50e6], "micro": [50e6, 300e6], "small": [300e6, 2e9], "large": [2e9, None]}
    assert [market_cap_bucket(x, b) for x in (10e6, 50e6, 1.5e9, 5e9, None)] == ["nano", "micro", "small", "large", None]


def test_post_deal_returns():
    s = bars([2.0, 2.0, 2.0, 2.2, 2.4, 1.0], start=date(2026, 10, 12))  # Oct 12..19
    idx = bars([100, 100, 100, 101, 102, 103], start=date(2026, 10, 12))
    bp = base_price(s, datetime(2026, 10, 15, 8, 0))       # base 2.0 from Oct 12-14
    rs = post_deal_returns(bp, s, idx, horizons=(1, 2, 3, 10))
    assert rs[0].day == date(2026, 10, 15) and rs[0].raw == pytest.approx(0.10)
    assert rs[0].index == pytest.approx(0.01) and rs[0].excess == pytest.approx(0.09)
    assert rs[2].raw == pytest.approx(-0.5)
    assert "stopped_trading_before_horizon" in rs[3].flags


def test_csv_price_source(tmp_path):
    (tmp_path / "TSTA.csv").write_text("date,open,high,low,close,volume,bid,shares_outstanding\n"
                                       "2026-10-14,1,1,1,1.05,1000,1.04,5000000\n2026-10-13,,,,#N/A,0,,\n")
    src = CsvPriceSource(tmp_path)
    b = src.bars("tsta", date(2026, 10, 1), date(2026, 10, 31))
    assert [x.day for x in b] == [date(2026, 10, 13), date(2026, 10, 14)]
    assert b[0].close is None and not b[0].traded and b[1].bid == 1.04
