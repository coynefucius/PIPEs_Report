"""Warrant valuation: Black-Scholes with realized volatility (SPEC §10.3).

Black-Scholes values a plain warrant and understates warrants with resets, ratchets or alternate
cashless exercise; outputs carry that caveat. Dilution from the warrant's own exercise is ignored, as
is market practice for small issues. No dividends.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

from ..prices.interface import Bar

TRADING_DAYS = 252


def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs_call(spot: float, strike: float, years: float, rate: float, vol: float) -> float:
    """European call value per share. `rate` is continuously compounded; `vol` annualized."""
    if spot <= 0:
        return 0.0
    if strike <= 0:
        return spot  # zero-strike / pre-funded: worth the share
    if years <= 0 or vol <= 0:
        return max(spot - strike * math.exp(-rate * max(years, 0.0)), 0.0)
    sq = vol * math.sqrt(years)
    d1 = (math.log(spot / strike) + (rate + 0.5 * vol * vol) * years) / sq
    d2 = d1 - sq
    return spot * norm_cdf(d1) - strike * math.exp(-rate * years) * norm_cdf(d2)


@dataclass(frozen=True)
class VolEstimate:
    value: float | None
    observations: int
    capped: bool
    window_end: date | None


def realized_vol(bars: list[Bar], end: date, window: int = 90, cap: float = 1.5, min_obs: int = 20
                 ) -> VolEstimate:
    """Annualized stdev of daily log returns over the last `window` traded closes up to `end` (inclusive)."""
    traded = [b for b in sorted(bars, key=lambda b: b.day) if b.traded and b.day <= end][-(window + 1):]
    rets = [math.log(b.close / a.close) for a, b in zip(traded, traded[1:])]  # type: ignore[operator]
    if len(rets) < min_obs:
        return VolEstimate(None, len(rets), False, traded[-1].day if traded else None)
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
    vol = math.sqrt(var * TRADING_DAYS)
    return VolEstimate(min(vol, cap), len(rets), vol > cap, traded[-1].day)


def years_between(start: date, end: date) -> float:
    return max((end - start).days, 0) / 365.25
