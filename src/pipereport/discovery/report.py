"""Phase 1 recall report. Written under data/reports/phase1 (gitignored): it names PrivateRaise
placements, which is vendor content and stays internal. docs/STATUS.md carries only aggregates."""

from __future__ import annotations

import csv
from dataclasses import asdict
from pathlib import Path

from .recall import RecallResult


def write_recall_report(res: RecallResult, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / f"recall_{res.month}_placements.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(asdict(res.placements[0]).keys()) if res.placements else ["key"])
        w.writeheader()
        for p in res.placements:
            w.writerow(asdict(p))
    with open(out_dir / f"recall_{res.month}_edgar_only.csv", "w", newline="", encoding="utf-8") as fh:
        fields = ["candidate_id", "cik", "issuer", "listing", "strength", "first_filed", "filings", "rules"]
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for row in sorted(res.edgar_only, key=lambda r: (r["strength"] != "strong", r["first_filed"])):
            w.writerow({**row, "rules": ",".join(row["rules"])})

    lines = [f"# Phase 1 recall vs PrivateRaise PIPE Daily: {res.month} (INTERNAL)", "",
             f"Recall: **{res.matched}/{res.benchmark} = {res.recall:.1%}** (target ≥ 95%)", "",
             f"Excluded from benchmark: {res.excluded}", "", "## Recall by PrivateRaise placement type", "",
             "| Placement type | Found | Total | Recall |", "|---|---|---|---|"]
    for t, (found, total) in sorted(res.by_deal_type.items(), key=lambda x: -x[1][1]):
        lines.append(f"| {t} | {found} | {total} | {found / total:.0%} |")
    lines += ["", "## Misses by reason", "", "| Reason | Count |", "|---|---|"]
    for k, v in sorted(res.misses_by_reason.items(), key=lambda x: -x[1]):
        lines.append(f"| {k} | {v} |")
    lines += ["", "## Missed placements", "", "| Issuer | Ticker | Exchange | Type | Status | Date | CIK | Reason |",
              "|---|---|---|---|---|---|---|---|"]
    for p in res.placements:
        if not p.matched_candidate:
            lines.append(f"| {p.issuer} | {p.ticker} | {p.exchange} | {p.deal_type} | {p.status} | {p.event_date} | "
                         f"{p.cik or ''} | {p.reason} |")
    strong = [r for r in res.edgar_only if r["strength"] == "strong"]
    lines += ["", f"## EDGAR candidates in {res.month} with no PrivateRaise placement", "",
              f"{len(res.edgar_only)} candidates ({len(strong)} strong). Unverified until Phase 2 extraction: "
              f"see `recall_{res.month}_edgar_only.csv`."]
    path = out_dir / f"recall_{res.month}.md"
    path.write_text("\n".join(lines) + "\n")
    return path
