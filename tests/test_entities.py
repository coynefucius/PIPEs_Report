from datetime import date

import yaml

from pipereport.entities import resolve as R
from pipereport.storage import db
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def setup(tmp_path):
    con = db.connect(tmp_path / "t.duckdb")
    R.load_seed(con, yaml.safe_load((REPO / "config" / "parties_seed.yaml").read_text()))
    R.load_structure(con, yaml.safe_load((REPO / "config" / "party_structure_seed.yaml").read_text()))
    return con


def test_normalize():
    assert R.normalize("H.C. Wainwright & Co., LLC") == "h c wainwright"
    assert R.normalize("Ellenoff Grossman & Schole LLP") == "ellenoff grossman and schole"
    assert R.normalize("Alpha Capital Anstalt") == "alpha capital"
    assert R.normalize("The Benchmark Company, LLC") == "benchmark"
    assert R.normalize("Anson Investments Master Fund LP (Cayman)") == "anson investments master fund"


def test_seed_loads_and_exact_match_is_flagged_unverified(tmp_path):
    con = setup(tmp_path)
    assert con.execute("SELECT count(*) FROM parties").fetchone()[0] >= 81
    r = R.resolve(con, "H.C. Wainwright & Co., LLC")
    assert r.party_id == "h_c_wainwright" and r.method == "exact_unverified"
    R.add_alias(con, "H.C. Wainwright & Co., LLC", r.party_id, verified=True, source="0000000001-26-000001",
                added_by="reviewer")
    assert R.resolve(con, "H.C. WAINWRIGHT & CO. LLC").method == "exact"


def test_fuzzy_never_auto_merges_against_unverified_or_below_threshold(tmp_path):
    con = setup(tmp_path)
    r = R.resolve(con, "Lincoln Park Capital Fund II")         # close to an unverified seed alias
    assert r.party_id is None and r.method in ("proposed", "unresolved")
    if r.method == "proposed":
        assert con.execute("SELECT count(*) FROM party_match_proposals").fetchone()[0] == 1
    assert R.resolve(con, "Completely Different Holdings").method == "unresolved"


def test_fuzzy_auto_only_against_verified_alias(tmp_path):
    con = setup(tmp_path)
    R.add_alias(con, "Lincoln Park Capital Fund, LLC", "lincoln_park_capital_fund", verified=True,
                source="0000000001-26-000002", added_by="reviewer")
    r = R.resolve(con, "Lincoln Park Capital Funds LLC")
    assert r.method == "fuzzy_auto" and r.party_id == "lincoln_park_capital_fund"
    assert con.execute("SELECT count(*) FROM merge_log WHERE method = 'fuzzy_auto'").fetchone()[0] == 1


def test_alias_collision_refused(tmp_path):
    con = setup(tmp_path)
    assert R.add_alias(con, "Maxim Group LLC", "aegis", verified=True, source="x", added_by="t") is False


def test_proposal_decision(tmp_path):
    con = setup(tmp_path)
    con.execute("INSERT INTO party_match_proposals (raw_name, party_id, score, method) VALUES "
                "('Hudson Bay Master Fund Ltd.', 'hudson_bay', 0.9, 'fuzzy')")
    R.decide_proposal(con, "Hudson Bay Master Fund Ltd.", "hudson_bay", True, "brian")
    assert R.resolve(con, "Hudson Bay Master Fund Ltd.").method == "exact"


def test_rollups_history_and_successors(tmp_path):
    con = setup(tmp_path)
    assert R.manager_of(con, R.slug("CVI Investments, Inc.")) == R.slug("Heights Capital Management")
    assert R.successor_of(con, R.slug("Schulte Roth & Zabel")) == R.slug("McDermott Will & Schulte")
    assert R.name_as_of(con, R.slug("Marcum"), date(2023, 1, 1)) == "Marcum"
