"""Pre-deal base price (SPEC §2.6) and discounts.

Rule: the base price is the median of the last 3 *traded* closes before the announcement. Whether the
announcement day's own close counts depends on when the announcement hit the tape (EDGAR acceptance
time or press-release time, Eastern):
  * pre-market (before 9:30)   -> the day's close is after the news: use closes through the prior day
  * intraday (9:30 to 16:00)   -> same: use closes through the prior day
  * after close (16:00 or later) -> the day's close preceded the news: it counts
  * unknown time               -> treated as intraday (conservative) and flagged
A day is "traded" when it has a positive close and positive volume. The rule never uses a single
print, and every irregularity is flagged for review rather than corrected silently.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from datetime import date, datetime, time

from ..prices.interface import Bar

MARKET_OPEN = time(9, 30)
MARKET_CLOSE = time(16, 0)


@dataclass(frozen=True)
class BasePriceParams:
    n_closes: int = 3
    max_lookback_days: int = 10           # traded closes must fall within this many trading days
    dispersion_ratio_max: float = 1.25    # max/min of the closes used
    extreme_move_pct: float = 0.30        # |daily return| that counts as extreme
    low_volume_frac: float = 0.20         # volume below this share of 20-day ADV is "low"


@dataclass
class BasePrice:
    value: float | None
    closes: list[tuple[date, float]] = field(default_factory=list)
    session: str = "unknown"
    flags: list[str] = field(default_factory=list)

    @property
    def needs_review(self) -> bool:
        return bool(self.flags)

    @property
    def last_close_date(self) -> date | None:
        return self.closes[-1][0] if self.closes else None


def classify_session(announced: datetime | date | None) -> str:
    if announced is None or not isinstance(announced, datetime):
        return "unknown"
    t = announced.time()
    if t < MARKET_OPEN:
        return "pre_market"
    if t < MARKET_CLOSE:
        return "intraday"
    return "after_close"


def base_price(bars: list[Bar], announced: datetime | date, params: BasePriceParams = BasePriceParams()
               ) -> BasePrice:
    session = classify_session(announced)
    ann_day = announced.date() if isinstance(announced, datetime) else announced
    include_same_day = session == "after_close"
    eligible = [b for b in bars if (b.day < ann_day or (include_same_day and b.day == ann_day))]
    eligible.sort(key=lambda b: b.day)
    res = BasePrice(None, session=session)
    if session == "unknown":
        res.flags.append("announcement_time_unknown")

    window = eligible[-params.max_lookback_days:]
    traded = [b for b in window if b.traded]
    if len(traded) < params.n_closes:
        res.flags.append(f"fewer_than_{params.n_closes}_traded_closes_in_{params.max_lookback_days}_days")
        if not traded:
            return res
    used = traded[-params.n_closes:]
    res.closes = [(b.day, float(b.close)) for b in used]  # type: ignore[arg-type]
    res.value = statistics.median(c for _, c in res.closes)

    closes = [c for _, c in res.closes]
    if max(closes) / min(closes) > params.dispersion_ratio_max:
        res.flags.append("close_dispersion")
    # Extreme move on low volume on any day used.
    idx = {b.day: i for i, b in enumerate(eligible)}
    for b in used:
        i = idx[b.day]
        prev = next((x for x in reversed(eligible[:i]) if x.traded), None)
        if prev is None or not prev.close:
            continue
        move = b.close / prev.close - 1  # type: ignore[operator]
        hist = [x.volume for x in eligible[max(0, i - 20):i] if x.volume]
        adv = sum(hist) / len(hist) if hist else None
        if abs(move) >= params.extreme_move_pct and (adv is None or (b.volume or 0) < params.low_volume_frac * adv):
            res.flags.append(f"extreme_move_low_volume:{b.day.isoformat()}")
    return res


def discount(price: float, reference: float) -> float:
    """Price relative to a reference: negative = discount, positive = premium."""
    if reference <= 0:
        raise ValueError("reference price must be positive")
    return price / reference - 1.0
