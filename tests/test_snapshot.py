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
