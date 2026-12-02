"""Entity resolution for investors, agents, law firms and other parties (SPEC §8).

Matching order: exact alias -> fuzzy -> (LLM proposal, Phase 3 with the API key) -> human confirmation.
  * An exact match on a normalized alias resolves immediately.
  * A fuzzy score at or above AUTO_THRESHOLD against a *verified* alias resolves and records the new
    alias, logged in `merge_log` with method 'fuzzy_auto'.
  * Scores between PROPOSE_THRESHOLD and AUTO_THRESHOLD create a proposal for a human. Never auto-merge
    below the threshold.
Credit goes to the party as named at the deal date (`name_as_of`) with a rollup to the manager
(`parent_party_id`) and to any successor firm (`party_history.successor_party_id`).
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import date
from difflib import SequenceMatcher

AUTO_THRESHOLD = 0.97
PROPOSE_THRESHOLD = 0.80

_LEGAL = r"(llc|l\.l\.c|lp|l\.p|llp|l\.l\.p|ltd|limited|inc|incorporated|corp|corporation|co|company|plc|" \
         r"pllc|p\.c|pc|gmbh|ag|sa|s\.a|nv|bv|anstalt)"
_LEGAL_RE = re.compile(rf"\b{_LEGAL}\b\.?", re.I)


def normalize(name: str) -> str:
    """Lowercase, '&' -> 'and', drop punctuation and legal-form suffixes, collapse spaces."""
    s = name.lower().replace("&", " and ").replace("’", "'")
    s = re.sub(r"\(.*?\)", " ", s)              # parentheticals such as (Cayman)
    s = _LEGAL_RE.sub(" ", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = re.sub(r"\bthe\b", " ", s)
    s = re.sub(r"(\s+and)+\s*$", "", " " + s)  # dangling 'and' left by '& Co.'
    return " ".join(s.split())


def similarity(a: str, b: str) -> float:
    """Token-order-insensitive similarity of two normalized names (0..1)."""
    ta, tb = " ".join(sorted(a.split())), " ".join(sorted(b.split()))
    return max(SequenceMatcher(None, a, b).ratio(), SequenceMatcher(None, ta, tb).ratio())


@dataclass
class Resolution:
    raw_name: str
    party_id: str | None
    method: str          # exact / fuzzy_auto / proposed / unresolved
    score: float


def _log(con, action: str, from_ref: str | None, to_party: str | None, score: float | None, method: str,
         decided_by: str, note: str | None = None) -> None:
    con.execute("INSERT INTO merge_log (log_id, action, from_ref, to_party_id, score, method, decided_by, note) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [uuid.uuid4().hex, action, from_ref, to_party, score, method,
                                                     decided_by, note])


def add_party(con, party_id: str, canonical_name: str, party_type: str, parent_party_id: str | None = None,
              notes: str | None = None) -> None:
    con.execute("INSERT INTO parties (party_id, canonical_name, party_type, parent_party_id, notes) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
                [party_id, canonical_name, party_type, parent_party_id, notes])


def add_alias(con, alias: str, party_id: str, *, verified: bool, source: str, added_by: str) -> bool:
    """Attach an alias. Refuses (returns False) if the normalized alias already points to another party."""
    n = normalize(alias)
    row = con.execute("SELECT party_id FROM party_aliases WHERE alias_norm = ?", [n]).fetchone()
    if row and row[0] != party_id:
        return False
    if row:
        if verified:
            con.execute("UPDATE party_aliases SET verified = true, source = ? WHERE alias_norm = ?", [source, n])
        return True
    con.execute("INSERT INTO party_aliases (alias_norm, alias, party_id, verified, source, added_by) "
                "VALUES (?, ?, ?, ?, ?, ?)", [n, alias, party_id, verified, source, added_by])
    _log(con, "add_alias", alias, party_id, None, "manual" if added_by != "system" else "seed", added_by, source)
    return True


def resolve(con, raw_name: str, context: str | None = None) -> Resolution:
    n = normalize(raw_name)
    row = con.execute("SELECT party_id, verified FROM party_aliases WHERE alias_norm = ?", [n]).fetchone()
    if row:
        # An unverified (seed) alias still resolves, but the caller must confirm it against the filing
        # (add_alias(..., verified=True, source=<accession>)) before the party is credited in print.
        return Resolution(raw_name, row[0], "exact" if row[1] else "exact_unverified", 1.0)
    best: tuple[float, str, bool] | None = None
    for alias_norm, party_id, verified in con.execute(
            "SELECT alias_norm, party_id, verified FROM party_aliases").fetchall():
        sc = similarity(n, alias_norm)
        if best is None or sc > best[0]:
            best = (sc, party_id, verified)
    if best and best[0] >= AUTO_THRESHOLD and best[2]:
        add_alias(con, raw_name, best[1], verified=False, source=context or "fuzzy", added_by="system")
        _log(con, "add_alias", raw_name, best[1], best[0], "fuzzy_auto", "system", context)
        return Resolution(raw_name, best[1], "fuzzy_auto", best[0])
    if best and best[0] >= PROPOSE_THRESHOLD:
        con.execute("INSERT INTO party_match_proposals (raw_name, party_id, score, method, context) "
                    "VALUES (?, ?, ?, 'fuzzy', ?) ON CONFLICT DO NOTHING", [raw_name, best[1], best[0], context])
        return Resolution(raw_name, None, "proposed", best[0])
    return Resolution(raw_name, None, "unresolved", best[0] if best else 0.0)


def decide_proposal(con, raw_name: str, party_id: str, accept: bool, decided_by: str) -> None:
    """Human decision on a proposal; acceptance adds the alias (verified, since a person confirmed it)."""
    con.execute("UPDATE party_match_proposals SET status = ? WHERE raw_name = ? AND party_id = ?",
                ["accepted" if accept else "rejected", raw_name, party_id])
    if accept:
        add_alias(con, raw_name, party_id, verified=True, source="human review", added_by=decided_by)
    else:
        _log(con, "reject_proposal", raw_name, party_id, None, "human", decided_by)


def manager_of(con, party_id: str) -> str:
    """Follow parent links to the top-level manager (cycle-safe)."""
    seen = set()
    cur = party_id
    while cur and cur not in seen:
        seen.add(cur)
        row = con.execute("SELECT parent_party_id FROM parties WHERE party_id = ?", [cur]).fetchone()
        if not row or not row[0]:
            return cur
        cur = row[0]
    return cur


def name_as_of(con, party_id: str, on: date) -> str:
    """Name the party used on a date (law-firm mergers, rebrands); falls back to the canonical name."""
    row = con.execute("""SELECT name FROM party_history WHERE party_id = ?
                         AND (valid_from IS NULL OR valid_from <= ?) AND (valid_to IS NULL OR valid_to > ?)
                         ORDER BY valid_from DESC NULLS LAST LIMIT 1""", [party_id, on, on]).fetchone()
    if row:
        return row[0]
    return con.execute("SELECT canonical_name FROM parties WHERE party_id = ?", [party_id]).fetchone()[0]


def successor_of(con, party_id: str) -> str:
    seen = set()
    cur = party_id
    while cur not in seen:
        seen.add(cur)
        row = con.execute("SELECT successor_party_id FROM party_history WHERE party_id = ? "
                          "AND successor_party_id IS NOT NULL LIMIT 1", [cur]).fetchone()
        if not row:
            return cur
        cur = row[0]
    return cur


PARTY_TYPES_BY_SEED_GROUP = {
    "eloc_ppa_providers": "investor_fund", "convert_pipe_investors": "investor_fund",
    "fpa_non_redemption_providers": "fpa_provider", "placement_agents_underwriters": "broker_dealer",
    "counsel": "law_firm",
}


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", normalize(name)).strip("_")


def load_seed(con, seed: dict) -> int:
    """Create seed parties (SPEC §8) with their search terms as UNVERIFIED aliases. Returns parties added."""
    n = 0
    for group, entries in seed.items():
        ptype = PARTY_TYPES_BY_SEED_GROUP.get(group, "other")
        for e in entries:
            pid = slug(e["name"])
            before = con.execute("SELECT count(*) FROM parties WHERE party_id = ?", [pid]).fetchone()[0]
            add_party(con, pid, e["name"], ptype, notes="seed: SPEC §8")
            n += 1 - before
            for t in [e["name"], *e.get("search_terms", [])]:
                add_alias(con, t, pid, verified=False, source="seed:SPEC §8", added_by="system")
    return n


def load_structure(con, structure: dict) -> None:
    """Vehicle -> manager rollups and name history from config/party_structure_seed.yaml."""
    for r in structure.get("rollups", []):
        add_party(con, slug(r["manager"]), r["manager"], "fund_manager", notes="seed: SPEC §8 rollup")
        add_party(con, slug(r["vehicle"]), r["vehicle"], "investor_fund", parent_party_id=slug(r["manager"]),
                  notes="seed: SPEC §8 rollup")
        con.execute("UPDATE parties SET parent_party_id = ? WHERE party_id = ? AND parent_party_id IS NULL",
                    [slug(r["manager"]), slug(r["vehicle"])])
        add_alias(con, r["vehicle"], slug(r["vehicle"]), verified=False, source="seed:SPEC §8", added_by="system")
        _log(con, "set_parent", slug(r["vehicle"]), slug(r["manager"]), None, "seed", "system", r.get("source"))
    for h in structure.get("history", []):
        pid = slug(h["name"])
        add_party(con, pid, h["name"], h.get("party_type", "other"), notes="seed: SPEC §8 history")
        succ = slug(h["successor"]) if h.get("successor") else None
        if succ:
            add_party(con, succ, h["successor"], h.get("party_type", "other"), notes="seed: SPEC §8 history")
        con.execute("INSERT INTO party_history (party_id, name, valid_from, valid_to, successor_party_id, event, source) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
                    [pid, h["name"], h.get("valid_from"), h.get("valid_to"), succ, h.get("event"), h.get("source")])
