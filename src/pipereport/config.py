"""Settings: config.yaml (non-secret) plus environment / .env (secrets and overrides)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]

# SEC fair access asks for "Sample Company Name AdminContact@<sample company domain>.com".
# www.sec.gov answers 403 "Undeclared Automated Tool" to any User-Agent without a contact email.
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def user_agent_is_declared(user_agent: str | None) -> bool:
    """True if the User-Agent names a contact email, as SEC fair access requires."""
    return bool(user_agent and _EMAIL_RE.search(user_agent))


@dataclass
class Settings:
    raw: dict[str, Any]
    repo_root: Path
    data_dir: Path
    sec_user_agent: str | None
    anthropic_api_key_set: bool
    env: dict[str, str] = field(default_factory=dict)

    # --- convenience accessors -------------------------------------------------
    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.raw
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    @property
    def sec_user_agent_declared(self) -> bool:
        return user_agent_is_declared(self.sec_user_agent)

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def http_cache_dir(self) -> Path:
        return self.data_dir / "http_cache"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "db" / "pipes.duckdb"

    @property
    def state_dir(self) -> Path:
        return self.data_dir / "state"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def reports_dir(self) -> Path:
        return self.data_dir / "reports"

    def ensure_dirs(self) -> None:
        for p in (self.raw_dir, self.http_cache_dir, self.db_path.parent, self.state_dir,
                  self.logs_dir, self.reports_dir):
            p.mkdir(parents=True, exist_ok=True)


def load_settings(config_path: Path | None = None, env_file: Path | None = None,
                  environ: dict[str, str] | None = None) -> Settings:
    """Load config.yaml and the environment. `environ` is injectable for tests."""
    repo_root = REPO_ROOT
    config_path = config_path or repo_root / "config.yaml"
    if environ is None:
        load_dotenv(env_file or repo_root / ".env", override=False)
        environ = dict(os.environ)

    with open(config_path, encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}

    data_dir_s = environ.get("PIPES_DATA_DIR") or (raw.get("paths") or {}).get("data_dir") or "./data"
    data_dir = Path(data_dir_s).expanduser()
    if not data_dir.is_absolute():
        data_dir = (repo_root / data_dir).resolve()

    ua = (environ.get("SEC_USER_AGENT") or "").strip() or None

    return Settings(
        raw=raw,
        repo_root=repo_root,
        data_dir=data_dir,
        sec_user_agent=ua,
        anthropic_api_key_set=bool((environ.get("ANTHROPIC_API_KEY") or "").strip()),
        env={k: v for k, v in environ.items() if k.startswith(("PIPES_", "SEC_"))},
    )
