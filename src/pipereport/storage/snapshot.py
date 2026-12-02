"""Durable snapshots of the database (DECISIONS D-015).

`export_snapshot` writes every table as Parquet (DuckDB EXPORT DATABASE) plus a manifest of row
counts, file hashes and the code commit. `import_snapshot` rebuilds a database from one. `publish`
commits a snapshot into a local clone of the private data repository and pushes it; the repository
URL is `storage.data_repo` in config.yaml and stays null until Brian approves creating it.

Raw EDGAR files are not snapshotted: they are re-downloadable and verified against the sha256 stored
in `documents` / `filings`.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import duckdb


def _git_commit(repo_root: Path) -> str | None:
    try:
        return subprocess.run(["git", "-C", str(repo_root), "rev-parse", "HEAD"], capture_output=True,
                              text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def export_snapshot(db_path: Path, out_dir: Path, repo_root: Path | None = None) -> dict:
    out_dir = Path(out_dir)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.parent.mkdir(parents=True, exist_ok=True)  # DuckDB creates the leaf directory only
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        con.execute(f"EXPORT DATABASE '{out_dir}' (FORMAT PARQUET)")
        tables = [r[0] for r in con.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main' ORDER BY 1").fetchall()]
        counts = {t: con.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0] for t in tables}
    finally:
        con.close()
    files = {}
    for p in sorted(out_dir.rglob("*")):
        if p.is_file():
            files[str(p.relative_to(out_dir))] = hashlib.sha256(p.read_bytes()).hexdigest()
    manifest = {"created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "code_commit": _git_commit(repo_root) if repo_root else None,
                "row_counts": counts, "files": files}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))
    return manifest


def import_snapshot(snapshot_dir: Path, db_path: Path) -> dict[str, int]:
    """Rebuild a database from a snapshot; refuses to overwrite an existing file. Verifies row counts."""
    db_path = Path(db_path)
    if db_path.exists():
        raise FileExistsError(f"{db_path} exists; restore into a new path")
    manifest = json.loads((Path(snapshot_dir) / "manifest.json").read_text())
    for rel, sha in manifest["files"].items():
        if hashlib.sha256((Path(snapshot_dir) / rel).read_bytes()).hexdigest() != sha:
            raise ValueError(f"snapshot file {rel} does not match its manifest hash")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db_path))
    try:
        con.execute(f"IMPORT DATABASE '{snapshot_dir}'")
        counts = {t: con.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0] for t in manifest["row_counts"]}
    finally:
        con.close()
    if counts != manifest["row_counts"]:
        raise ValueError(f"row counts differ after restore: {counts} vs {manifest['row_counts']}")
    return counts


def publish(snapshot_dir: Path, clone_dir: Path, repo_url: str, message: str) -> str:
    """Copy a snapshot into a clone of the data repo as `db/`, commit and push. Returns the new commit."""
    clone_dir = Path(clone_dir)
    if not (clone_dir / ".git").exists():
        subprocess.run(["git", "clone", repo_url, str(clone_dir)], check=True)
    target = clone_dir / "db"
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(snapshot_dir, target)
    subprocess.run(["git", "-C", str(clone_dir), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(clone_dir), "commit", "-q", "-m", message], check=True)
    subprocess.run(["git", "-C", str(clone_dir), "push", "-q"], check=True)
    return subprocess.run(["git", "-C", str(clone_dir), "rev-parse", "HEAD"], capture_output=True, text=True,
                          check=True).stdout.strip()
