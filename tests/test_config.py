from pathlib import Path

from pipereport.config import load_settings, user_agent_is_declared

REPO = Path(__file__).resolve().parents[1]


def test_user_agent_needs_contact_email():
    assert user_agent_is_declared("Example Research ops@example.org")
    assert not user_agent_is_declared("pipereport/0.1")
    assert not user_agent_is_declared("")
    assert not user_agent_is_declared(None)


def test_load_settings_env_overrides(tmp_path):
    s = load_settings(REPO / "config.yaml", environ={"PIPES_DATA_DIR": str(tmp_path / "d"),
                                                     "SEC_USER_AGENT": "Org ops@example.org"})
    assert s.data_dir == tmp_path / "d"
    assert s.sec_user_agent_declared
    assert not s.anthropic_api_key_set
    assert s.get("sec.max_requests_per_second") <= 8
    assert s.get("publisher.disclose_affiliation") is False
    assert s.get("internal_edition.enabled") is False
    assert s.get("llm.bulk_model") == "claude-sonnet-5-5"


def test_default_data_dir_is_inside_repo_and_gitignored():
    s = load_settings(REPO / "config.yaml", environ={})
    assert s.data_dir == REPO / "data"
    assert "data/" in (REPO / ".gitignore").read_text().splitlines()
