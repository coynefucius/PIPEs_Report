"""League-table credit engine (SPEC §13).

Credit rules (published in the Methodology section):
  * Full credit: every party named in a role gets the deal's full size and a count of 1 (industry
    standard). An apportioned view splits the size equally among the parties in that role; investor
    size uses the disclosed allocation, and when only the aggregate is disclosed it is split equally and
    marked as an estimate.
  * Undisclosed parties are not credited. Terminated deals are excluded. Deals below the minimum size
    (config `scope.min_deal_size_usd_league`) are excluded from rankings but counted in totals.
  * Credit rolls up from vehicle to manager (`parties.parent_party_id`) and to successor firms.
  * Deal size by type: cash funded for converts (C), gross proceeds for everything else. ELOC (type A)
    commitments are never added to other types' proceeds: ELOCs appear in overall tables by count with
    $0, and in their own ELOC table by committed $ (D-016).
  * `pct_verified`: share of the party's credited deals whose role is backed by a reviewed EDGAR citation.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from ..entities.resolve import manager_of, successor_of

ROLE_GROUPS = {
    "investors": {"investor"},
    "placement_agents": {"placement_agent", "underwriter"},
    "issuer_counsel": {"issuer_counsel"},
    "investor_counsel": {"investor_counsel"},
    "agent_counsel": {"agent_counsel", "underwriter_counsel"},
    "law_firms_combined": {"issuer_counsel", "investor_counsel", "agent_counsel", "underwriter_counsel",
                           "spac_counsel", "target_counsel"},
}


def quarter_of(d: date) -> str:
    return f"{d.year}Q{(d.month - 1) // 3 + 1}"


def prior_quarter(q: str) -> str:
    y, n = int(q[:4]), int(q[-1])
    return f"{y - 1}Q4" if n == 1 else f"{y}Q{n - 1}"


def quarters_for(period: str, q: str) -> list[str]:
    y, n = int(q[:4]), int(q[-1])
    if period == "quarter":
        return [q]
    if period == "ytd":
        return [f"{y}Q{i}" for i in range(1, n + 1)]
    if period == "ltm":
        out, cur = [], q
        for _ in range(4):
            out.append(cur)
            cur = prior_quarter(cur)
        return out
    raise ValueError(period)


@dataclass
class Row:
    rank: int
    party_id: str
    party_name: str
    deals: int
    usd: float
    share: float
    avg_usd: float
    apportioned_usd: float
    apportioned_share: float
    pct_verified: float
    has_estimates: bool
    prior_rank: int | None = None
    rank_change: int | None = None


@dataclass
class Table:
    role_group: str
    period: str
    quarter: str
    primary_type: str | None
    rows: list[Row] = field(default_factory=list)
    total_deals: int = 0
    total_usd: float = 0.0
    excluded_below_min: int = 0


def _deal_size(primary_type: str, gross: float | None, cash_funded: float | None, committed: float | None,
               eloc_table: bool) -> float:
    if primary_type == "A":
        return (committed or 0.0) if eloc_table else 0.0
    if primary_type == "C":
        return cash_funded or gross or 0.0
    return gross or 0.0


def build_table(con, role_group: str, quarter: str, period: str = "quarter", primary_type: str | None = None,
                min_size: float = 1_000_000.0, _with_prior: bool = True) -> Table:
    quarters = quarters_for(period, quarter)
    eloc_table = primary_type == "A"
    roles = ROLE_GROUPS[role_group]
    deals = con.execute(f"""
        SELECT deal_id, primary_type, gross_proceeds_usd, cash_funded_usd, committed_usd
        FROM deals WHERE status <> 'terminated' AND quarter IN ({",".join("?" * len(quarters))})
        {"AND primary_type = ?" if primary_type else ""}""",
        quarters + ([primary_type] if primary_type else [])).fetchall()
    t = Table(role_group, period, quarter, primary_type)
    sizes = {}
    for deal_id, pt, gross, cash, committed in deals:
        s = _deal_size(pt, gross, cash, committed, eloc_table)
        t.total_deals += 1
        t.total_usd += s
        if s < min_size and not (pt == "A" and not eloc_table):
            t.excluded_below_min += 1
            continue
        sizes[deal_id] = s
    if not sizes:
        return t

    parties = con.execute(f"""
        SELECT dp.deal_id, dp.party_id, dp.role, dp.allocation_usd, dp.is_estimate,
               (dp.accession IS NOT NULL AND dp.quote IS NOT NULL) AS cited
        FROM deal_parties dp
        WHERE dp.party_id IS NOT NULL AND dp.role IN ({",".join("?" * len(roles))})
          AND dp.deal_id IN ({",".join("?" * len(sizes))})""", list(roles) + list(sizes)).fetchall()

    by_deal: dict[str, list] = defaultdict(list)
    for row in parties:
        by_deal[row[0]].append(row)

    agg: dict[str, dict] = defaultdict(lambda: {"deals": set(), "usd": 0.0, "app": 0.0, "verified": set(),
                                                "estimate": False})
    for deal_id, rows in by_deal.items():
        size = sizes[deal_id]
        credited: dict[str, dict] = {}
        for _, pid, role, alloc, est, cited in rows:
            top = successor_of(con, manager_of(con, pid))
            c = credited.setdefault(top, {"alloc": 0.0, "has_alloc": False, "est": False, "cited": False})
            if alloc is not None:
                c["alloc"] += alloc
                c["has_alloc"] = True
            c["est"] = c["est"] or bool(est)
            c["cited"] = c["cited"] or bool(cited)
        n = len(credited)
        investor_view = role_group == "investors"
        for top, c in credited.items():
            a = agg[top]
            a["deals"].add(deal_id)
            a["usd"] += size
            if investor_view and c["has_alloc"]:
                a["app"] += c["alloc"]
                a["estimate"] = a["estimate"] or c["est"]
            else:
                a["app"] += size / n
                if investor_view:
                    a["estimate"] = True          # equal split of an aggregate
            if c["cited"]:
                a["verified"].add(deal_id)

    eligible_usd = sum(sizes.values()) or 1.0
    names = dict(con.execute("SELECT party_id, canonical_name FROM parties").fetchall())
    ranked = sorted(agg.items(), key=lambda kv: (-kv[1]["usd"], -len(kv[1]["deals"]), names.get(kv[0], kv[0])))
    for i, (pid, a) in enumerate(ranked, 1):
        nd = len(a["deals"])
        t.rows.append(Row(i, pid, names.get(pid, pid), nd, a["usd"], a["usd"] / eligible_usd,
                          a["usd"] / nd if nd else 0.0, a["app"], a["app"] / eligible_usd,
                          len(a["verified"]) / nd if nd else 0.0, a["estimate"]))
    if _with_prior and period == "quarter":
        prev = build_table(con, role_group, prior_quarter(quarter), period, primary_type, min_size, _with_prior=False)
        prev_rank = {r.party_id: r.rank for r in prev.rows}
        for r in t.rows:
            r.prior_rank = prev_rank.get(r.party_id)
            r.rank_change = (r.prior_rank - r.rank) if r.prior_rank else None
    return t


def rows_below_verification(table: Table, threshold: float = 0.90) -> list[Row]:
    """League rows that fail the SPEC §15 build gate (default 90% primary-source verified)."""
    return [r for r in table.rows if r.pct_verified < threshold]
