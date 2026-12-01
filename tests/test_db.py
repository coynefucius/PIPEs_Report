from datetime import date

from pipereport.storage import db


def test_migrations_idempotent_and_upsert_merges(tmp_path):
    con = db.connect(tmp_path / "t.duckdb")
    assert db.migrate(con) == []  # already applied by connect()
    db.upsert_filing(con, accession="0000000001-26-000001", cik=1, form="8-K", items=["3.02"],
                     filed_at=date(2026, 11, 30), discovered_via="efts")
    db.upsert_filing(con, accession="0000000001-26-000001", cik=1, form="8-K", company_name="TEST ISSUER ONE INC",
                     discovered_via="daily_index")
    row = con.execute("SELECT company_name, items, discovered_via FROM filings").fetchone()
    assert row == ("TEST ISSUER ONE INC", ["3.02"], ["daily_index", "efts"])
    con.close()
