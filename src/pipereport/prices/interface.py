"""The `prices` interface (SPEC §4): every metric reads market data through this, never a vendor directly.

Implementations: `CsvPriceSource` reads per-ticker daily bar files (e.g. Bloomberg exports that Brian
pulls into `data/market/bars/`). Further sources (an API vendor) implement the same protocol.

Bar file format (CSV, one file per security, named `<TICKER>.csv`):
    date,open,high,low,close,volume,bid,shares_outstanding
`close` is the official closing price (4:00 pm ET auction for listed stocks). `bid` is the closing bid
(Nasdaq's bid-price test uses it); blank if not available. Dates are trading days, ascending.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class Bar:
    day: date
    close: float | None
    volume: float | None = None
    open: float | None = None
    high: float | None = None
    low: float | None = None
    bid: float | None = None
    shares_outstanding: float | None = None

    @property
    def traded(self) -> bool:
        return self.close is not None and self.close > 0 and (self.volume or 0) > 0


class PriceSource(Protocol):
    def bars(self, symbol: str, start: date, end: date) -> list[Bar]: ...
    def index_levels(self, index: str, start: date, end: date) -> list[Bar]: ...


def _f(s: str | None) -> float | None:
    s = (s or "").strip()
    if not s or s.upper() in ("N/A", "#N/A", "NA", "NULL"):
        return None
    return float(s.replace(",", ""))


class CsvPriceSource:
    def __init__(self, folder: Path, index_folder: Path | None = None) -> None:
        self.folder = Path(folder)
        self.index_folder = Path(index_folder) if index_folder else self.folder / "indices"

    @staticmethod
    def _read(path: Path, start: date, end: date) -> list[Bar]:
        if not path.exists():
            return []
        out = []
        with open(path, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                d = date.fromisoformat(row["date"].strip()[:10])
                if start <= d <= end:
                    out.append(Bar(d, _f(row.get("close")), _f(row.get("volume")), _f(row.get("open")),
                                   _f(row.get("high")), _f(row.get("low")), _f(row.get("bid")),
                                   _f(row.get("shares_outstanding"))))
        return sorted(out, key=lambda b: b.day)

    def bars(self, symbol: str, start: date, end: date) -> list[Bar]:
        return self._read(self.folder / f"{symbol.upper()}.csv", start, end)

    def index_levels(self, index: str, start: date, end: date) -> list[Bar]:
        return self._read(self.index_folder / f"{index}.csv", start, end)
