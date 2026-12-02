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


DATA_REPO_README = """# pipes_report_data (private)

Durable data for the PIPEs report pipeline (code: the PIPEs_Report repository). Written by
`make snapshot`; never edit by hand.

- `db/`: the latest DuckDB database exported as Parquet, with `manifest.json` (row counts, file
  hashes, code commit). Restore with `pipereport.storage.snapshot.import_snapshot`. Git history keeps
  every earlier snapshot.
- `vendor/`: parsed vendor records (PrivateRaise PIPE Daily). Licensed vendor content: internal use
  only, never copied into client deliverables.

Raw EDGAR filings are not stored here: they are re-downloaded on demand and checked against the
sha256 recorded in the database.
"""


def publish(snapshot_dir: Path, clone_dir: Path, repo_url: str, message: str,
            extra: dict[str, list[Path]] | None = None) -> str | None:
    """Copy a snapshot into a clone of the data repo as `db/` (plus `extra` files under the given
    folder names), commit and push. Returns the new commit, or None when nothing changed."""
    clone_dir = Path(clone_dir)
    if not (clone_dir / ".git").exists():
        clone_dir.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "-q", repo_url, str(clone_dir)], check=True)
    git = ["git", "-C", str(clone_dir)]
    subprocess.run(git + ["pull", "-q", "--ff-only"], check=False)
    target = clone_dir / "db"
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(snapshot_dir, target)
    for folder, files in (extra or {}).items():
        dest = clone_dir / folder
        dest.mkdir(parents=True, exist_ok=True)
        for f in files:
            shutil.copy2(f, dest / Path(f).name)
    readme = clone_dir / "README.md"
    if not readme.exists() or "pipes_report_data" not in readme.read_text(errors="replace"):
        readme.write_text(DATA_REPO_README)
    subprocess.run(git + ["add", "-A"], check=True)
    if subprocess.run(git + ["diff", "--cached", "--quiet"]).returncode == 0:
        return None
    subprocess.run(git + ["commit", "-q", "-m", message], check=True)
    subprocess.run(git + ["push", "-q", "origin", "HEAD"], check=True)
    return subprocess.run(git + ["rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
