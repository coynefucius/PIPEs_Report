"""Live checks against public endpoints. Run with `make test-network`."""
import pytest

from pipereport.config import load_settings
from pipereport.edgar.client import EdgarClient

pytestmark = pytest.mark.network


def test_efts_live():
    with EdgarClient.from_settings(load_settings()) as c:
        page = c.efts(q='"standby equity purchase agreement"')
        assert page["hits"]["total"]["value"] > 0


def test_submissions_live():
    with EdgarClient.from_settings(load_settings()) as c:
        assert c.submissions(320193)["cik"].lstrip("0") == "320193"
