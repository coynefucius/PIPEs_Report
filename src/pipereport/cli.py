"""Command-line entry point: `python -m pipereport.cli <command>` (wrapped by the Makefile)."""

from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta

from .config import load_settings

NOT_BUILT = {
    "backfill": "Phase 5", "daily": "Phase 7", "qa": "Phase 6", "league": "Phase 3",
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


def _month_bounds(month: str) -> tuple[date, date]:
    y, m = (int(x) for x in month.split("-"))
    start = date(y, m, 1)
    end = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1))
    return start, end


def cmd_discover(args: argparse.Namespace) -> int:
    from .discovery import candidates, efts_sweep, index_sweep
    from .edgar.client import EdgarClient
    settings = load_settings()
    if not settings.sec_user_agent_declared:
        print("SEC_USER_AGENT is not set (needs an org name and contact email); see docs/STATUS.md.", file=sys.stderr)
        return 2
    start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
    with EdgarClient.from_settings(settings) as client:
        if not args.skip_index:
            r = index_sweep.sweep(settings, client, start, end)
            print(f"index sweep: {r.filings} filings, {r.issuers_profiled} issuers profiled, "
                  f"{len(r.structured_note_ciks)} structured-note CIKs, days without index: {r.days_without_index}")
            (settings.reports_dir / "phase1").mkdir(parents=True, exist_ok=True)
            (settings.reports_dir / "phase1" / f"structured_note_ciks_{start}_{end}.txt").write_text(
                "\n".join(map(str, r.structured_note_ciks)))
        if not args.skip_fulltext:
            from .discovery import fulltext
            ft = fulltext.build_and_sweep(settings, client, start, end, progress=lambda s: print(s, flush=True))
            print(f"local full-text index: {ft}")
        if not args.skip_efts:
            e = efts_sweep.sweep(settings, client, start, end, progress=lambda s: None)
            print(f"EFTS sweeps: {e.queries} queries, {e.hits} hits, {e.filings_new} filings not in the index sweep, "
                  f"{len(e.errors)} errors, truncated: {e.truncated}")
        print(f"requests: {client.stats}")
    from .storage import db as dbmod
    snc_file = settings.reports_dir / "phase1" / f"structured_note_ciks_{start}_{end}.txt"
    snc = {int(x) for x in snc_file.read_text().split()} if snc_file.exists() else set()
    con = dbmod.connect(settings.db_path)
    try:
        counts = candidates.build(con, start, end, snc)
    finally:
        con.close()
    print(f"candidates: {counts}")
    return 0


def cmd_recall(args: argparse.Namespace) -> int:
    from .discovery import recall
    from .discovery.report import write_recall_report
    from .storage import db as dbmod
    from .vendors import privateraise
    settings = load_settings()
    start, end = _month_bounds(args.month)
    folder = settings.data_dir / "vendor" / "privateraise" / "pipe_daily"
    con = dbmod.connect(settings.db_path)
    try:
        loaded = privateraise.ingest(con, folder)
        res = recall.run(con, folder, start, end)
    finally:
        con.close()
    path = write_recall_report(res, settings.reports_dir / "phase1")
    print(f"vendor records loaded: {loaded}")
    print(f"recall {res.month}: {res.matched}/{res.benchmark} = {res.recall:.1%}  excluded: {res.excluded}")
    print(f"misses by reason: {res.misses_by_reason}")
    print(f"EDGAR-only candidates in month: {len(res.edgar_only)}")
    print(f"report: {path}")
    return 0


def cmd_snapshot(args: argparse.Namespace) -> int:
    from datetime import datetime, timezone

    from .storage.snapshot import export_snapshot, publish
    settings = load_settings()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = settings.data_dir / "snapshots" / stamp
    m = export_snapshot(settings.db_path, out, settings.repo_root)
    print(f"snapshot {out}: {m['row_counts']}")
    repo = settings.get("storage.data_repo")
    if repo:
        vendor_dir = settings.data_dir / "vendor" / "privateraise" / "pipe_daily"
        extra = {"vendor/privateraise/pipe_daily": sorted(vendor_dir.glob("records_*.jsonl"))
                 + sorted(vendor_dir.glob("manifest_*.jsonl"))}
        commit = publish(out, settings.data_dir / "snapshot_repo", repo,
                         f"Snapshot {stamp} (code {m['code_commit']})", extra)
        print(f"published to {repo} at {commit}" if commit else "data repo already up to date")
    else:
        print("storage.data_repo not configured: snapshot kept locally only")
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
    d = sub.add_parser("discover", help="Phase 1 discovery: index sweep, EFTS sweeps, deal candidates")
    d.add_argument("--start", required=True)
    d.add_argument("--end", required=True)
    d.add_argument("--skip-index", action="store_true")
    d.add_argument("--skip-efts", action="store_true")
    d.add_argument("--skip-fulltext", action="store_true")
    d.set_defaults(func=cmd_discover)
    rc = sub.add_parser("recall", help="Phase 1 recall vs PrivateRaise for a month (YYYY-MM)")
    rc.add_argument("--month", required=True)
    rc.set_defaults(func=cmd_recall)
    sub.add_parser("snapshot", help="export the database as Parquet and publish it to the data repo"
                   ).set_defaults(func=cmd_snapshot)
    for name in NOT_BUILT:
        sp = sub.add_parser(name, help=f"not built yet ({NOT_BUILT[name]})")
        sp.add_argument("rest", nargs="*")
        sp.set_defaults(func=cmd_not_built)
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
