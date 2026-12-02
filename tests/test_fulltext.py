from pipereport.discovery.fulltext import FullTextIndex, IndexDoc, html_to_text, parse_filing_index, wanted

INDEX_PAGE = """<table class="tableFile" summary="Document Format Files">
<tr><th>Seq</th><th>Description</th><th>Document</th><th>Type</th><th>Size</th></tr>
<tr><td>1</td><td>8-K</td><td><a href="/ix?doc=/Archives/edgar/data/1/000000000126000001/test-8k.htm">test-8k.htm</a></td><td>8-K</td><td>41234</td></tr>
<tr><td>2</td><td>SECURITIES PURCHASE AGREEMENT</td><td><a href="/Archives/edgar/data/1/000000000126000001/ex10-1.htm">ex10-1.htm</a></td><td>EX-10.1</td><td>201234</td></tr>
<tr><td>3</td><td>LOGO</td><td><a href="/Archives/edgar/data/1/000000000126000001/logo.jpg">logo.jpg</a></td><td>GRAPHIC</td><td>5000</td></tr>
<tr><td>4</td><td>XBRL</td><td><a href="/Archives/edgar/data/1/000000000126000001/test-20261130.xsd">x.xsd</a></td><td>EX-101.SCH</td><td>3000</td></tr>
</table>"""


def test_parse_filing_index_and_selection():
    docs = parse_filing_index(INDEX_PAGE)
    assert [d.filename for d in docs] == ["test-8k.htm", "ex10-1.htm", "logo.jpg", "test-20261130.xsd"]
    assert docs[1] == IndexDoc(2, "SECURITIES PURCHASE AGREEMENT", "ex10-1.htm", "EX-10.1", 201234)
    assert [d.filename for d in docs if wanted(d, "8-K")] == ["test-8k.htm", "ex10-1.htm"]


def test_html_to_text_strips_markup_and_hidden_xbrl():
    html = (b"<html><head><style>p{}</style></head><body><ix:header>hidden facts</ix:header>"
            b"<p>The Company entered into a Securities&nbsp;Purchase Agreement</p><p>for pre-funded warrants.</p></body></html>")
    t = html_to_text(html)
    assert "Securities Purchase Agreement" in t and "pre-funded warrants" in t
    assert "hidden facts" not in t and "p{}" not in t


def test_fts_phrase_search(tmp_path):
    fti = FullTextIndex(tmp_path / "f.sqlite")
    fti.add("0000000001-26-000001", "ex10-1.htm", "EX-10.1", 1, "2026-10-05",
            "This Standby Equity Purchase Agreement is entered into with pre-funded warrants.", "x")
    fti.add("0000000001-26-000001", "ex10-1.htm", "EX-10.1", 1, "2026-10-05", "duplicate ignored", "x")
    fti.commit()
    assert fti.phrase("standby equity purchase agreement") == [("0000000001-26-000001", "ex10-1.htm", "EX-10.1")]
    assert fti.phrase("pre-funded warrants")
    assert fti.phrase("equity line") == []
    assert fti.phrase("3(a)(10)") == []
