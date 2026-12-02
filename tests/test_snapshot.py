from datetime import date

import pytest

from pipereport.storage import db
from pipereport.storage.snapshot import export_snapshot, import_snapshot


def test_snapshot_round_trip(tmp_path):
    con = db.connect(tmp_path / "a.duckdb")
    db.upsert_filing(con, accession="0000000001-26-000001", cik=1, form="8-K", items=["3.02"],
                     filed_at=date(2026, 10, 5), discovered_via="daily_index")
    con.close()
    m = export_snapshot(tmp_path / "a.duckdb", tmp_path / "nested" / "snap")
    assert m["row_counts"]["filings"] == 1 and m["files"]
    counts = import_snapshot(tmp_path / "nested" / "snap", tmp_path / "b.duckdb")
    assert counts == m["row_counts"]
    con = db.connect(tmp_path / "b.duckdb")
    assert con.execute("SELECT items FROM filings").fetchone()[0] == ["3.02"]
    assert db.migrate(con) == []  # migration history restored too
    with pytest.raises(FileExistsError):
        import_snapshot(tmp_path / "nested" / "snap", tmp_path / "b.duckdb")


def test_snapshot_detects_tampering(tmp_path):
    con = db.connect(tmp_path / "a.duckdb")
    con.close()
    m = export_snapshot(tmp_path / "a.duckdb", tmp_path / "snap")
    victim = tmp_path / "snap" / next(iter(m["files"]))
    victim.write_bytes(victim.read_bytes() + b"x")
    with pytest.raises(ValueError):
        import_snapshot(tmp_path / "snap", tmp_path / "c.duckdb")


def test_publish_to_a_git_remote(tmp_path):
    import subprocess

    from pipereport.storage.snapshot import publish
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "clone", "-q", str(remote), str(seed)], check=True)
    (seed / "README.md").write_text("# pipes_report_data\n")
    for cmd in (["add", "-A"], ["-c", "user.email=t@example.org", "-c", "user.name=t", "commit", "-q", "-m", "init"],
                ["push", "-q", "origin", "HEAD"]):
        subprocess.run(["git", "-C", str(seed)] + cmd, check=True)

    con = db.connect(tmp_path / "a.duckdb")
    con.close()
    export_snapshot(tmp_path / "a.duckdb", tmp_path / "snap")
    vend = tmp_path / "records_x.jsonl"
    vend.write_text('{"a": 1}\n')
    clone = tmp_path / "clone"
    env_cfg = ["-c", "user.email=t@example.org", "-c", "user.name=t"]
    subprocess.run(["git", "clone", "-q", str(remote), str(clone)], check=True)
    subprocess.run(["git", "-C", str(clone), "config", "user.email", "t@example.org"], check=True)
    subprocess.run(["git", "-C", str(clone), "config", "user.name", "t"], check=True)
    c1 = publish(tmp_path / "snap", clone, str(remote), "snap 1", {"vendor/pr": [vend]})
    assert c1 and (clone / "db" / "manifest.json").exists() and (clone / "vendor" / "pr" / "records_x.jsonl").exists()
    assert publish(tmp_path / "snap", clone, str(remote), "snap 2", {"vendor/pr": [vend]}) is None  # no change
    log = subprocess.run(["git", "--git-dir", str(remote), "log", "--oneline"], capture_output=True, text=True).stdout
    assert "snap 1" in log and env_cfg
