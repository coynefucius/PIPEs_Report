"""Immutable on-disk stores.

RawStore   -- write-once store of EDGAR filing files, keyed by (CIK, accession, filename).
              SPEC §2.7: raw filings are cached immutably by accession. A second write of
              different bytes never overwrites; the new bytes go to `conflicts/` for review.
HttpCache  -- TTL cache for everything that is not a filing file (indexes, JSON APIs, web pages).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

_ACCESSION_RE = re.compile(r"^(\d{10})-?(\d{2})-?(\d{6})$")


def normalize_accession(accession: str) -> str:
    """'000123456726000001' or '0001234567-26-000001' -> '0001234567-26-000001'."""
    m = _ACCESSION_RE.match(accession.strip())
    if not m:
        raise ValueError(f"not an EDGAR accession number: {accession!r}")
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"


def sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _safe_filename(filename: str) -> str:
    if not filename or "/" in filename or "\\" in filename or filename in (".", "..") or "\x00" in filename:
        raise ValueError(f"unsafe filename: {filename!r}")
    return filename


class ImmutableConflictError(Exception):
    """Raised when bytes for an already-stored filing file differ from what is on disk."""

    def __init__(self, path: Path, existing_sha: str, new_sha: str, conflict_path: Path) -> None:
        super().__init__(f"{path} already stored with sha256 {existing_sha[:12]}; "
                         f"new bytes {new_sha[:12]} saved to {conflict_path} for review")
        self.path, self.existing_sha, self.new_sha, self.conflict_path = path, existing_sha, new_sha, conflict_path


@dataclass(frozen=True)
class StoredObject:
    path: Path
    sha256: str
    size: int
    created: bool


def _atomic_write(path: Path, content: bytes, read_only: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with open(tmp, "wb") as fh:
        fh.write(content)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    if read_only:
        os.chmod(path, 0o444)


class RawStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def path_for(self, cik: int | str, accession: str, filename: str) -> Path:
        return self.root / "edgar" / str(int(cik)) / normalize_accession(accession) / _safe_filename(filename)

    def exists(self, cik: int | str, accession: str, filename: str) -> bool:
        return self.path_for(cik, accession, filename).exists()

    def get(self, cik: int | str, accession: str, filename: str) -> bytes | None:
        p = self.path_for(cik, accession, filename)
        return p.read_bytes() if p.exists() else None

    def put(self, cik: int | str, accession: str, filename: str, content: bytes) -> StoredObject:
        p = self.path_for(cik, accession, filename)
        digest = sha256_bytes(content)
        if p.exists():
            existing = sha256_bytes(p.read_bytes())
            if existing == digest:
                return StoredObject(p, digest, len(content), created=False)
            conflict = (self.root / "conflicts" / str(int(cik)) / normalize_accession(accession)
                        / f"{filename}.{digest[:12]}")
            _atomic_write(conflict, content, read_only=True)
            raise ImmutableConflictError(p, existing, digest, conflict)
        _atomic_write(p, content, read_only=True)
        return StoredObject(p, digest, len(content), created=True)


@dataclass(frozen=True)
class CachedResponse:
    url: str
    content: bytes
    fetched_at: float
    status: int
    content_type: str | None


class HttpCache:
    def __init__(self, root: Path, clock=time.time) -> None:
        self.root = Path(root)
        self._clock = clock

    def _paths(self, url: str) -> tuple[Path, Path]:
        key = hashlib.sha256(url.encode("utf-8")).hexdigest()
        host = re.sub(r"[^A-Za-z0-9.-]", "_", url.split("//", 1)[-1].split("/", 1)[0])
        base = self.root / host / key[:2] / key
        return base.with_suffix(".body"), base.with_suffix(".json")

    def get(self, url: str, max_age: float | None) -> CachedResponse | None:
        """Return the cached response if present and younger than `max_age` seconds.

        max_age=None means the resource is immutable and never expires.
        """
        body_p, meta_p = self._paths(url)
        if not (body_p.exists() and meta_p.exists()):
            return None
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        if max_age is not None and self._clock() - meta["fetched_at"] > max_age:
            return None
        return CachedResponse(url, body_p.read_bytes(), meta["fetched_at"], meta["status"], meta.get("content_type"))

    def put(self, url: str, content: bytes, status: int = 200, content_type: str | None = None) -> CachedResponse:
        body_p, meta_p = self._paths(url)
        now = self._clock()
        _atomic_write(body_p, content, read_only=False)
        meta = {"url": url, "fetched_at": now, "status": status, "content_type": content_type,
                "sha256": sha256_bytes(content), "size": len(content)}
        _atomic_write(meta_p, json.dumps(meta).encode("utf-8"), read_only=False)
        return CachedResponse(url, content, now, status, content_type)
