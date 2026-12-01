"""Command-line entry point: `python -m pipereport.cli <command>` (wrapped by the Makefile)."""

from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta

from .config import load_settings

NOT_BUILT = {
    "backfill": "Phase 5", "daily": "Phase 1/7", "qa": "Phase 6", "league": "Phase 3",
    "report": "Phase 6", "cut": "Phase 7", "freeze": "Phase 7",
}


def previous_business_day(d: date) -> date:
    d -= timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def cmd_probe(args: argparse.Namespace) -> int:
    from .sources.probe import run_probes, write_outputs
    settings = load_settings()
    results = run_probes(settings, progress=lambda s: print(s, flush=True))
    j, m = write_outputs(results, settings.repo_root / "docs")
    counts: dict[str, int] = {}
    for r in results:
        counts[r.status] = counts.get(r.status, 0) + 1
    print(f"\n{len(results)} sources: {counts}\nwrote {j} and {m}")
    return 0


def cmd_phase0(args: argparse.Namespace) -> int:
    from . import phase0
    settings = load_settings()
    d = date.fromisoformat(args.date) if args.date else previous_business_day(date.today())
    res = phase0.run(settings, d)
    print(f"Phase 0 test pull for {res.date}")
    print(f"  User-Agent declared: {res.user_agent_declared}")
    print(f"  Route A (daily index + headers): {res.route_a_status}")
    print(f"  Route B (EDGAR full-text search): {res.route_b_status}")
    print(f"  Route C (submissions JSON):       {res.route_c_status}")
    print(f"  8-K/8-K/A filings seen: {res.filings_total}  by route: {res.filings_by_route}")
    print(f"  Item 3.02 by route: {res.item_302_by_route}  union: {res.item_302_union}")
    print(f"  Disagreements on Item 3.02: {len(res.disagreements)}")
    for x in res.disagreements:
        print(f"    {x}")
    print(f"  Requests: {res.requests}")
    print(f"  CSV: {res.csv_path}")
    for r in res.rows_302:
        print(f"    {r['company'][:45]:45s} {r['tickers'] or '':10s} {r['form']:6s} {r['accession']}")
    return 0


def cmd_not_built(args: argparse.Namespace) -> int:
    print(f"`{args.command}` is not built yet (arrives in {NOT_BUILT[args.command]}; see docs/SPEC.md §18).",
          file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pipereport")
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("probe", help="check reachability of every source").set_defaults(func=cmd_probe)
    p0 = sub.add_parser("phase0-test", help="pull one day's 8-Ks and list Item 3.02 filings")
    p0.add_argument("--date", help="YYYY-MM-DD (default: previous business day)")
    p0.set_defaults(func=cmd_phase0)
    for name in NOT_BUILT:
        sp = sub.add_parser(name, help=f"not built yet ({NOT_BUILT[name]})")
        sp.add_argument("rest", nargs="*")
        sp.set_defaults(func=cmd_not_built)
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
