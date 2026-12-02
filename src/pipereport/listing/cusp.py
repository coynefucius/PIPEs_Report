"""'On the cusp' watchlist indicators and score (SPEC §11.4).

A descriptive screen of public data, not a prediction of delisting. Every name shows its component
breakdown. Thresholds come from `reference/listing_rules.json` (rule citations) and are passed in, so
nothing here hard-codes a listing standard. Rules that are approved but not yet effective, or stayed,
are computed "if effective" and labeled with their status.

Score = sum over components of weight x intensity, intensity in [0, 1]. Default weights (config
`listing.cusp_weights`, sum 100):
  bid_streak 20       consecutive business days with closing bid below the minimum bid / 30
  bid_share_30 10     share of the last 30 business days below the minimum bid
  accelerated 15      consecutive days at or below the accelerated trigger / trigger length
  low_price_floor 5   any close below a low-price floor (e.g. $0.25) in the last 30 days
  equity 15           stockholders' equity shortfall vs the threshold (1 if negative equity)
  market_value 10     30-day average market value / MVLS below the value floor
  reverse_split 10    1 if split in the last 12 months, else cumulative 2-year ratio / limit
  filing_stress 15    NT filing 4, going concern 4, cash runway < 6 months 4, auditor change or non-reliance 3
Financing capacity (shelf, ELOC/ATM room) is reported beside the score, not scored.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from ..prices.interface import Bar

DEFAULT_WEIGHTS = {"bid_streak": 20, "bid_share_30": 10, "accelerated": 15, "low_price_floor": 5, "equity": 15,
                   "market_value": 10, "reverse_split": 10, "filing_stress": 15}


@dataclass(frozen=True)
class Thresholds:
    min_bid: float = 1.00                 # e.g. Nasdaq 5550(a)(2); pass the value from listing_rules.json
    bid_window: int = 30                  # consecutive business days
    accelerated_price: float | None = 0.10
    accelerated_days: int = 10
    low_price_floor: float | None = None  # e.g. 0.25 where approved
    low_price_floor_status: str = "effective"
    equity_min: float | None = None
    value_floor: float | None = None      # e.g. $5mm MVLS / market cap
    value_floor_status: str = "effective"
    reverse_split_ratio_limit: float | None = None


@dataclass
class IssuerFacts:
    bars: list[Bar]                       # daily bars up to as_of; `bid` preferred, `close` as fallback
    stockholders_equity: float | None = None
    shares_outstanding: float | None = None
    nt_filing_recent: bool = False
    going_concern: bool = False
    cash: float | None = None
    quarterly_operating_burn: float | None = None   # positive number = cash used per quarter
    auditor_change_or_non_reliance: bool = False
    reverse_split_last_12m: bool = False
    cumulative_split_ratio_2y: float | None = None  # e.g. 50 for 1-for-50 in total
    shelf_capacity_usd: float | None = None
    eloc_atm_capacity_usd: float | None = None


@dataclass
class Cusp:
    score: float
    components: dict[str, float] = field(default_factory=dict)       # weighted points
    indicators: dict[str, object] = field(default_factory=dict)      # raw values behind each component
    labels: list[str] = field(default_factory=list)                  # e.g. rule status caveats


def _price(b: Bar) -> float | None:
    return b.bid if b.bid is not None else b.close


def streak_below(bars: list[Bar], level: float, inclusive: bool = False) -> int:
    n = 0
    for b in reversed(bars):
        p = _price(b)
        if p is None:
            break
        if p < level or (inclusive and p <= level):
            n += 1
        else:
            break
    return n


def count_below(bars: list[Bar], level: float, window: int) -> int:
    return sum(1 for b in bars[-window:] if _price(b) is not None and _price(b) < level)


def avg_market_value(bars: list[Bar], shares: float | None, window: int = 30) -> float | None:
    vals = [b.close * (b.shares_outstanding or shares) for b in bars[-window:]
            if b.close is not None and (b.shares_outstanding or shares)]
    return sum(vals) / len(vals) if vals else None


def compute(facts: IssuerFacts, th: Thresholds, weights: dict[str, float] | None = None, as_of: date | None = None
            ) -> Cusp:
    w = {**DEFAULT_WEIGHTS, **(weights or {})}
    bars = sorted([b for b in facts.bars if as_of is None or b.day <= as_of], key=lambda b: b.day)
    ind: dict[str, object] = {}
    inten: dict[str, float] = {}
    labels: list[str] = []

    s = streak_below(bars, th.min_bid)
    c30 = count_below(bars, th.min_bid, 30)
    ind.update(bid_streak_days=s, days_below_min_bid_last_30=c30, flag_15_of_30=c30 >= 15)
    inten["bid_streak"] = min(s / th.bid_window, 1.0)
    inten["bid_share_30"] = c30 / 30

    if th.accelerated_price is not None:
        a = streak_below(bars, th.accelerated_price, inclusive=True)
        ind["accelerated_streak_days"] = a
        inten["accelerated"] = min(a / th.accelerated_days, 1.0)
    if th.low_price_floor is not None:
        lo = count_below(bars, th.low_price_floor, 30)
        ind["days_below_low_price_floor_last_30"] = lo
        inten["low_price_floor"] = 1.0 if lo else 0.0
        if th.low_price_floor_status != "effective":
            labels.append(f"low-price floor computed as if effective (status: {th.low_price_floor_status})")

    if th.equity_min is not None and facts.stockholders_equity is not None:
        se = facts.stockholders_equity
        ind["stockholders_equity"] = se
        inten["equity"] = 1.0 if se <= 0 else max(0.0, min(1.0, (th.equity_min - se) / th.equity_min))
    if th.value_floor is not None:
        mv = avg_market_value(bars, facts.shares_outstanding)
        ind["avg_market_value_30d"] = mv
        if mv is not None:
            inten["market_value"] = max(0.0, min(1.0, (th.value_floor - mv) / th.value_floor)) if mv < th.value_floor else 0.0
        if th.value_floor_status != "effective":
            labels.append(f"value floor computed as if effective (status: {th.value_floor_status})")

    if facts.reverse_split_last_12m:
        inten["reverse_split"] = 1.0
    elif th.reverse_split_ratio_limit and facts.cumulative_split_ratio_2y:
        inten["reverse_split"] = min(facts.cumulative_split_ratio_2y / th.reverse_split_ratio_limit, 1.0)
    ind.update(reverse_split_last_12m=facts.reverse_split_last_12m,
               cumulative_split_ratio_2y=facts.cumulative_split_ratio_2y)

    runway = None
    if facts.cash is not None and facts.quarterly_operating_burn and facts.quarterly_operating_burn > 0:
        runway = 3.0 * facts.cash / facts.quarterly_operating_burn          # months
    ind.update(nt_filing_recent=facts.nt_filing_recent, going_concern=facts.going_concern,
               cash_runway_months=runway, auditor_change_or_non_reliance=facts.auditor_change_or_non_reliance)
    stress = (4 * facts.nt_filing_recent + 4 * facts.going_concern + 4 * (runway is not None and runway < 6)
              + 3 * facts.auditor_change_or_non_reliance) / 15
    inten["filing_stress"] = stress

    ind.update(shelf_capacity_usd=facts.shelf_capacity_usd, eloc_atm_capacity_usd=facts.eloc_atm_capacity_usd)
    comps = {k: round(w[k] * v, 2) for k, v in inten.items() if k in w}
    return Cusp(round(sum(comps.values()), 1), comps, ind, labels)
