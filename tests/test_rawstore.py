import os

import pytest

from pipereport.storage.rawstore import (HttpCache, ImmutableConflictError, RawStore,
                                         normalize_accession)


def test_normalize_accession():
    assert normalize_accession("000000000126000001") == "0000000001-26-000001"
    assert normalize_accession("0000000001-26-000001") == "0000000001-26-000001"
    with pytest.raises(ValueError):
        normalize_accession("12-34")


def test_write_once_and_idempotent(tmp_path):
    rs = RawStore(tmp_path)
    o1 = rs.put(1, "0000000001-26-000001", "doc.htm", b"hello")
    assert o1.created and o1.path.read_bytes() == b"hello"
    assert not os.access(o1.path, os.W_OK) or os.geteuid() == 0  # read-only (root ignores mode bits)
    o2 = rs.put("0000000001", "000000000126000001", "doc.htm", b"hello")
    assert not o2.created and o2.sha256 == o1.sha256
    assert rs.get(1, "0000000001-26-000001", "doc.htm") == b"hello"


def test_conflicting_bytes_never_overwrite(tmp_path):
    rs = RawStore(tmp_path)
    rs.put(1, "0000000001-26-000001", "doc.htm", b"original")
    with pytest.raises(ImmutableConflictError) as ei:
        rs.put(1, "0000000001-26-000001", "doc.htm", b"changed")
    assert rs.get(1, "0000000001-26-000001", "doc.htm") == b"original"
    assert ei.value.conflict_path.read_bytes() == b"changed"


@pytest.mark.parametrize("bad", ["../x", "a/b", "", ".."])
def test_rejects_unsafe_filenames(tmp_path, bad):
    with pytest.raises(ValueError):
        RawStore(tmp_path).put(1, "0000000001-26-000001", bad, b"x")


def test_http_cache_ttl(tmp_path):
    now = [1000.0]
    c = HttpCache(tmp_path, clock=lambda: now[0])
    c.put("https://data.sec.gov/x.json", b"{}")
    assert c.get("https://data.sec.gov/x.json", max_age=60).content == b"{}"
    now[0] += 61
    assert c.get("https://data.sec.gov/x.json", max_age=60) is None
    assert c.get("https://data.sec.gov/x.json", max_age=None) is not None  # immutable resources never expire
    assert c.get("https://data.sec.gov/other.json", max_age=None) is None
