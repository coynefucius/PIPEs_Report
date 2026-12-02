import pytest

from pipereport.entities import resolve as R
from pipereport.league.engine import build_table, prior_quarter, quarters_for, rows_below_verification
from pipereport.storage import db


def setup(tmp_path):
    con = db.connect(tmp_path / "t.duckdb")
    for pid, name, parent in [("mgr_a", "Manager A", None), ("veh_a1", "Vehicle A1", "mgr_a"),
                              ("veh_a2", "Vehicle A2", "mgr_a"), ("fund_b", "Fund B", None),
                              ("agent_x", "Agent X", None), ("agent_y", "Agent Y", None)]:
        R.add_party(con, pid, name, "investor_fund", parent)
    deals = [  # deal_id, type, status, quarter, gross, cash, committed
        ("d1", "B", "closed", "2026Q3", 10e6, None, None),
        ("d2", "B", "closed", "2026Q3", 4e6, None, None),
        ("d3", "C", "closed", "2026Q3", None, 3e6, None),       # convert: cash funded counts
        ("d4", "B", "terminated", "2026Q3", 50e6, None, None),  # excluded
        ("d5", "B", "closed", "2026Q3", 0.5e6, None, None),     # below min: totals only
        ("d6", "A", "closed", "2026Q3", None, None, 20e6),      # ELOC: $0 in overall tables
        ("d7", "B", "closed", "2026Q2", 8e6, None, None),
    ]
    for d in deals:
        con.execute("INSERT INTO deals (deal_id, cik, primary_type, status, quarter, gross_proceeds_usd, "
                    "cash_funded_usd, committed_usd) VALUES (?, 1, ?, ?, ?, ?, ?, ?)",
                    [d[0], d[1], d[2], d[3], d[4], d[5], d[6]])
    dp = [  # deal, raw, party, role, alloc, est, cited
        ("d1", "Vehicle A1", "veh_a1", "investor", 6e6, False, True),
        ("d1", "Vehicle A2", "veh_a2", "investor", 1e6, False, True),
        ("d1", "Fund B", "fund_b", "investor", 3e6, False, False),
        ("d2", "Fund B", "fund_b", "investor", None, False, True),
        ("d2", "Vehicle A1", "veh_a1", "investor", None, False, True),
        ("d3", "Fund B", "fund_b", "investor", 3e6, False, True),
        ("d4", "Fund B", "fund_b", "investor", 50e6, False, True),
        ("d5", "Fund B", "fund_b", "investor", 0.5e6, False, True),
        ("d6", "Fund B", "fund_b", "investor", None, False, True),
        ("d7", "Vehicle A2", "veh_a2", "investor", 8e6, False, True),
        ("d1", "Agent X", "agent_x", "placement_agent", None, False, True),
        ("d2", "Agent X", "agent_x", "placement_agent", None, False, True),
        ("d2", "Agent Y", "agent_y", "placement_agent", None, False, False),
    ]
    for d in dp:
        con.execute("INSERT INTO deal_parties (deal_id, party_name_raw, party_id, role, allocation_usd, is_estimate, "
                    "accession, quote) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [d[0], d[1], d[2], d[3], d[4], d[5], "acc" if d[6] else None, "q" if d[6] else None])
    return con


def test_periods():
    assert prior_quarter("2026Q1") == "2025Q4"
    assert quarters_for("ytd", "2026Q3") == ["2026Q1", "2026Q2", "2026Q3"]
    assert quarters_for("ltm", "2026Q1") == ["2026Q1", "2025Q4", "2025Q3", "2025Q2"]


def test_investor_table(tmp_path):
    con = setup(tmp_path)
    t = build_table(con, "investors", "2026Q3")
    assert t.total_deals == 5 and t.excluded_below_min == 1          # d4 terminated, d5 below min
    assert t.total_usd == pytest.approx(17.5e6)                       # d1+d2+d3+d5, ELOC $0
    rows = {r.party_id: r for r in t.rows}
    # Fund B: d1, d2, d3, d6 (ELOC counted, $0) -> 10 + 4 + 3 = 17m full credit
    assert rows["fund_b"].deals == 4 and rows["fund_b"].usd == pytest.approx(17e6)
    # Manager A rolls up two vehicles in d1 (one credit) plus d2
    assert rows["mgr_a"].deals == 2 and rows["mgr_a"].usd == pytest.approx(14e6)
    # Apportioned: d1 disclosed 7m to A; d2 aggregate split equally (2m each) -> estimate
    assert rows["mgr_a"].apportioned_usd == pytest.approx(9e6) and rows["mgr_a"].has_estimates
    assert rows["fund_b"].pct_verified == pytest.approx(3 / 4)
    assert [r.party_id for r in t.rows] == ["fund_b", "mgr_a"]
    assert rows["mgr_a"].prior_rank == 1 and rows["mgr_a"].rank_change == -1


def test_eloc_table_uses_commitments(tmp_path):
    con = setup(tmp_path)
    t = build_table(con, "investors", "2026Q3", primary_type="A")
    assert [(r.party_id, r.usd) for r in t.rows] == [("fund_b", 20e6)]


def test_agent_table_and_verification_gate(tmp_path):
    con = setup(tmp_path)
    t = build_table(con, "placement_agents", "2026Q3")
    rows = {r.party_id: r for r in t.rows}
    assert rows["agent_x"].usd == pytest.approx(14e6) and rows["agent_x"].apportioned_usd == pytest.approx(12e6)
    assert [r.party_id for r in rows_below_verification(t)] == ["agent_y"]
    t_ytd = build_table(con, "investors", "2026Q3", period="ytd")
    assert {r.party_id: r.deals for r in t_ytd.rows}["mgr_a"] == 3
