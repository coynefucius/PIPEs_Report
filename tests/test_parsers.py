import json
from datetime import date, datetime

from pipereport.edgar.efts import group_hits
from pipereport.edgar.headers import item_from_description, parse_sgml_header, parse_text_header
from pipereport.edgar.index import filter_forms, parse_master_index, unique_filings
from pipereport.phase0 import parse_display_name


def test_master_index(fixtures):
    entries = parse_master_index((fixtures / "master.20261130.idx").read_text())
    assert len(entries) == 5
    e = entries[0]
    assert (e.cik, e.form, e.date_filed, e.accession) == (1, "8-K", date(2026, 11, 30), "0000000001-26-000001")
    eightk = unique_filings(filter_forms(entries, {"8-K", "8-K/A"}))
    assert [x.accession for x in eightk] == ["0000000001-26-000001", "0000000002-26-000002"]


def test_full_index_date_format():
    text = "CIK|Company Name|Form Type|Date Filed|Filename\n----\n7|X CO|D|2026-07-01|edgar/data/7/0000000007-26-000007.txt\n"
    assert parse_master_index(text)[0].date_filed == date(2026, 7, 1)


def test_sgml_header(fixtures):
    h = parse_sgml_header((fixtures / "0000000001-26-000001.hdr.sgml").read_text())
    assert h.accession == "0000000001-26-000001"
    assert h.form == "8-K"
    assert h.items == ["1.01", "3.02", "9.01"]
    assert h.filed == date(2026, 11, 30)
    assert h.accepted == datetime(2026, 11, 30, 16, 30, 15)
    assert h.period == date(2026, 11, 25)
    f = h.primary_filer
    assert (f.cik, f.name, f.sic, f.state_of_incorporation, f.business_state) == (
        1, "TEST ISSUER ONE INC", "2834", "NV", "NY")  # mail-address state (NV) is not the business state


def test_text_header_maps_item_descriptions(fixtures):
    h = parse_text_header((fixtures / "0000000001-26-000001.txt").read_text())
    assert h.items == ["1.01", "3.02", "9.01"]
    assert not h.unmapped_items
    assert h.primary_filer.name == "TEST ISSUER ONE INC"  # former name ignored
    assert h.primary_filer.sic == "2834"


def test_item_from_description():
    assert item_from_description("Unregistered Sales of Equity Securities") == "3.02"
    assert item_from_description("Notice of Delisting or Failure to Satisfy a Continued Listing Rule or Standard; "
                                 "Transfer of Listing") == "3.01"
    assert item_from_description("Something Else Entirely") is None


def test_efts_grouping(fixtures):
    page = json.loads((fixtures / "efts_8k_20261130_sample.json").read_text())
    filings = group_hits(page["hits"]["hits"])
    assert len(filings) == 3
    f = filings["0002065708-26-000016"]
    assert f.items == ["3.02"] and f.ciks == [2065708] and f.file_date == date(2026, 11, 30)
    assert f.primary_document == "andg-20261002.htm"


def test_display_name():
    assert parse_display_name("Andersen Group Inc.  (ANDG)  (CIK 0002065708)") == ("Andersen Group Inc.", "ANDG")
    assert parse_display_name("Some Trust  (CIK 0000000009)") == ("Some Trust", None)
