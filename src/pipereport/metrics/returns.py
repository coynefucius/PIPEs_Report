"""Post-deal performance (SPEC §10.5).

Horizon T+k is the close of the k-th trading session that closes after the announcement:
  pre-market or intraday announcement on day D -> T+1 is D's close
  after-close announcement on day D            -> T+1 is the next session's close
Return = close(T+k) / base price - 1. The index return runs from the close of the last day used in
the base price to the close of T+k; excess return = stock return - index return. If the stock stops
trading before T+k (e.g. delisting), the last traded close is used and the result is flagged.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from ..prices.interface import Bar
from .pricing import BasePrice


@dataclass
class HorizonReturn:
    horizon: int
    day: date | None
    raw: float | None
    index: float | None
    excess: float | None
    flags: list[str] = field(default_factory=list)


def post_deal_returns(base: BasePrice, bars: list[Bar], index_bars: list[Bar], horizons=(1, 5, 30, 90),
                      ) -> list[HorizonReturn]:
    out: list[HorizonReturn] = []
    if base.value is None or base.last_close_date is None:
        return [HorizonReturn(h, None, None, None, None, ["no_base_price"]) for h in horizons]
    anchor = base.last_close_date
    after = [b for b in sorted(bars, key=lambda b: b.day) if b.day > anchor]
    # Sessions that close after the announcement: for after-close news on day D the anchor is D itself.
    traded_after = [b for b in after if b.traded]
    idx = {b.day: b.close for b in index_bars if b.close}
    idx_anchor = idx.get(anchor)
    for h in horizons:
        flags: list[str] = []
        if len(after) >= h:
            day = after[h - 1].day
            bar = after[h - 1]
            if not bar.traded:
                prior = [b for b in traded_after if b.day <= day]
                if not prior:
                    out.append(HorizonReturn(h, day, None, None, None, ["no_trade_by_horizon"]))
                    continue
                bar = prior[-1]
                flags.append("no_trade_on_horizon_day_used_prior_close")
        elif traded_after:
            bar, day = traded_after[-1], traded_after[-1].day
            flags.append("stopped_trading_before_horizon")
        else:
            out.append(HorizonReturn(h, None, None, None, None, ["no_trades_after_announcement"]))
            continue
        raw = bar.close / base.value - 1  # type: ignore[operator]
        ir = None
        if idx_anchor and idx.get(day):
            ir = idx[day] / idx_anchor - 1
        else:
            flags.append("index_level_missing")
        out.append(HorizonReturn(h, day, raw, ir, (raw - ir) if ir is not None else None, flags))
    return out
