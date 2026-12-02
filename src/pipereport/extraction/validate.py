"""Validation rules for extracted deals (SPEC §7.3) and the publishability gate (SPEC §2.1, §2.4).

Rules return ValidationIssue objects; any issue sends the deal to the review queue. Nothing here
corrects a value: it only says what does not reconcile.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

GROSS_TOLERANCE = 0.005          # 0.5 %
FEE_TOLERANCE = 0.01             # 1 % of the fee
COVERAGE_TOLERANCE = 0.01        # 1 percentage point
EXCHANGE_CAP_PCT = 0.1999


@dataclass(frozen=True)
class ValidationIssue:
    rule: str
    severity: str        # high / medium / low
    fields: tuple[str, ...]
    message: str


def v(ex: dict[str, Any], name: str) -> Any:
    """Value of an extracted field (accepts Extracted dicts or bare values)."""
    x = ex.get(name)
    return x.get("value") if isinstance(x, dict) else x


def _d(x: Any) -> date | None:
    if isinstance(x, date):
        return x
    try:
        return date.fromisoformat(str(x)) if x else None
    except ValueError:
        return None


def _close(a: float, b: float, rel: float) -> bool:
    return abs(a - b) <= rel * max(abs(a), abs(b), 1e-9)


def check_gross(ex) -> list[ValidationIssue]:
    gross, price = v(ex, "gross_proceeds_usd"), v(ex, "price_per_share")
    shares, pf = v(ex, "common_shares"), v(ex, "prefunded_warrants") or 0
    if None in (gross, price, shares):
        return []
    nominal = v(ex, "prefunded_exercise_price") or 0
    expected = shares * price + pf * (price - nominal)
    if not _close(gross, expected, GROSS_TOLERANCE):
        return [ValidationIssue("gross_reconciles", "high",
                                ("gross_proceeds_usd", "common_shares", "prefunded_warrants", "price_per_share"),
                                f"gross {gross:,.0f} vs shares x price + pre-funded {expected:,.0f}")]
    return []


def warrant_coverage(ex) -> float | None:
    legs = v(ex, "warrant_legs") or []
    base = (v(ex, "common_shares") or 0) + (v(ex, "prefunded_warrants") or 0)
    inv = [l for l in legs if "agent" not in str(l.get("series", "")).lower()
           and "pre-funded" not in str(l.get("series", "")).lower() and "prefunded" not in str(l.get("series", "")).lower()]
    if not base or not inv or any(l.get("shares") is None for l in inv):
        return None
    return 100.0 * sum(l["shares"] for l in inv) / base


def check_coverage(ex) -> list[ValidationIssue]:
    stated, computed = v(ex, "total_warrant_coverage_pct"), warrant_coverage(ex)
    if stated is None or computed is None:
        return []
    if abs(stated - computed) > COVERAGE_TOLERANCE * 100:
        return [ValidationIssue("coverage_recomputes", "medium", ("total_warrant_coverage_pct", "warrant_legs"),
                                f"stated coverage {stated:.1f}% vs {computed:.1f}% from legs")]
    return []


def check_conversion_vs_base(ex, base_price: float | None) -> list[ValidationIssue]:
    cp = v(ex, "conversion_price_fixed") or v(ex, "conversion_price")
    if base_price is None or cp is None or cp >= base_price:
        return []
    if not (v(ex, "flag_variable_price") or v(ex, "conversion_discount_pct") is not None):
        return [ValidationIssue("conversion_below_base_flags", "medium",
                                ("conversion_price_fixed", "flag_variable_price"),
                                f"conversion price {cp} below base {base_price} but no discount/variable flag")]
    return []


def check_fees(ex) -> list[ValidationIssue]:
    pct, usd, gross = v(ex, "agent_cash_fee_pct"), v(ex, "agent_cash_fee_usd"), v(ex, "gross_proceeds_usd")
    if None in (pct, usd, gross):
        return []
    if not _close(pct / 100 * gross, usd, FEE_TOLERANCE):
        return [ValidationIssue("fee_reconciles", "medium", ("agent_cash_fee_pct", "agent_cash_fee_usd"),
                                f"{pct}% of {gross:,.0f} = {pct / 100 * gross:,.0f} vs stated {usd:,.0f}")]
    return []


def check_exchange_cap(ex, shares_outstanding_pre: float | None) -> list[ValidationIssue]:
    cap = v(ex, "exchange_cap_shares")
    if cap is None or not shares_outstanding_pre:
        return []
    expected = EXCHANGE_CAP_PCT * shares_outstanding_pre
    if not _close(cap, expected, 0.02):
        return [ValidationIssue("exchange_cap_consistent", "medium", ("exchange_cap_shares",),
                                f"cap {cap:,.0f} vs 19.99% of {shares_outstanding_pre:,.0f} = {expected:,.0f}")]
    return []


DATE_ORDER = [("announcement_date", "closing_date"), ("signing_date", "closing_date"),
              ("pricing_date", "closing_date"), ("signing_date", "termination_date")]


def check_dates(ex) -> list[ValidationIssue]:
    out = []
    for a, b in DATE_ORDER:
        da, db = _d(v(ex, a)), _d(v(ex, b))
        if da and db and db < da:
            out.append(ValidationIssue("date_order", "high", (a, b), f"{b} {db} precedes {a} {da}"))
    return out


def check_sources_agree(values_by_source: dict[str, dict[str, Any]]) -> list[ValidationIssue]:
    """Same field extracted from different documents (e.g. press release vs 8-K body) must agree."""
    out = []
    fields = set().union(*(set(x) for x in values_by_source.values())) if values_by_source else set()
    for f in sorted(fields):
        vals = {src: v(ex, f) for src, ex in values_by_source.items() if v(ex, f) is not None}
        distinct = {str(x) for x in vals.values()}
        if len(distinct) > 1:
            nums = [x for x in vals.values() if isinstance(x, (int, float))]
            if len(nums) == len(vals) and _close(max(nums), min(nums), 1e-6):
                continue
            out.append(ValidationIssue("sources_agree", "high", (f,), f"{f} differs across documents: {vals}"))
    return out


def validate(ex: dict[str, Any], *, base_price: float | None = None,
             shares_outstanding_pre: float | None = None) -> list[ValidationIssue]:
    return (check_gross(ex) + check_coverage(ex) + check_conversion_vs_base(ex, base_price) + check_fees(ex)
            + check_exchange_cap(ex, shares_outstanding_pre) + check_dates(ex))


def publishable(term: dict[str, Any]) -> tuple[bool, str]:
    """Gate for the export layer: a published field needs a primary-source citation (SPEC §2.1, §2.4)."""
    st = term.get("source_type")
    if st == "edgar":
        if not term.get("accession") or not term.get("document"):
            return False, "edgar term without accession/document"
        if term.get("value") is not None and not term.get("quote"):
            return False, "edgar term without supporting quote"
        return True, ""
    if st == "derived":
        return (bool(term.get("derived_from")), "" if term.get("derived_from") else "derived term without inputs")
    return False, f"source_type {st!r} is not publishable"
