"""Risk-free curve for Black-Scholes: U.S. Treasury constant-maturity (par) yields.

Yields are quoted in percent on a bond-equivalent (semiannual) basis; Black-Scholes needs a
continuously compounded rate: r = 2 * ln(1 + y / 200). Interpolation is linear in maturity, flat
beyond the ends. The curve is loaded from a CSV with columns `date,tenor_years,yield_pct`, written by
a loader (FRED H.15 series, or a Bloomberg pull) so the metric code never depends on one website.
"""

from __future__ import annotations

import bisect
import csv
import math
from datetime import date
from pathlib import Path

# FRED H.15 series id -> tenor in years
FRED_SERIES = {"DGS1MO": 1 / 12, "DGS3MO": 0.25, "DGS6MO": 0.5, "DGS1": 1.0, "DGS2": 2.0, "DGS3": 3.0,
               "DGS5": 5.0, "DGS7": 7.0, "DGS10": 10.0, "DGS20": 20.0, "DGS30": 30.0}


def bey_to_continuous(yield_pct: float) -> float:
    return 2.0 * math.log(1.0 + yield_pct / 200.0)


class Curve:
    def __init__(self, points: dict[date, dict[float, float]]) -> None:
        self.points = {d: dict(sorted(p.items())) for d, p in points.items() if p}
        self.dates = sorted(self.points)

    @classmethod
    def from_csv(cls, path: Path) -> "Curve":
        pts: dict[date, dict[float, float]] = {}
        with open(path, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                y = row["yield_pct"].strip()
                if not y or y == ".":
                    continue
                pts.setdefault(date.fromisoformat(row["date"]), {})[float(row["tenor_years"])] = float(y)
        return cls(pts)

    def curve_on(self, d: date) -> tuple[date, dict[float, float]]:
        """The latest curve on or before d (curves are not published on holidays)."""
        i = bisect.bisect_right(self.dates, d) - 1
        if i < 0:
            raise LookupError(f"no Treasury curve on or before {d}")
        cd = self.dates[i]
        return cd, self.points[cd]

    def rate(self, d: date, years: float) -> float:
        """Continuously compounded risk-free rate for maturity `years`, as of date d."""
        _, pts = self.curve_on(d)
        ts, ys = list(pts.keys()), list(pts.values())
        if years <= ts[0]:
            y = ys[0]
        elif years >= ts[-1]:
            y = ys[-1]
        else:
            j = bisect.bisect_left(ts, years)
            t0, t1, y0, y1 = ts[j - 1], ts[j], ys[j - 1], ys[j]
            y = y0 + (y1 - y0) * (years - t0) / (t1 - t0)
        return bey_to_continuous(y)


def fred_csv_to_curve_csv(fred_text: str, out: Path) -> int:
    """Convert a FRED multi-series fredgraph.csv into the curve CSV format. Returns rows written."""
    lines = [l for l in fred_text.splitlines() if l.strip()]
    header = [h.strip() for h in lines[0].split(",")]
    n = 0
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["date", "tenor_years", "yield_pct"])
        for line in lines[1:]:
            cells = [c.strip() for c in line.split(",")]
            for name, val in zip(header[1:], cells[1:]):
                if name in FRED_SERIES and val not in ("", "."):
                    w.writerow([cells[0], FRED_SERIES[name], val])
                    n += 1
    return n
