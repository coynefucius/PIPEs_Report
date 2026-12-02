"""Field catalog for extraction (SPEC §3.3, §7, §12.3).

Every extracted field comes back as an Extracted value:
    {value, unit, quote, document, locator, confidence, null_reason}
where `quote` is verbatim text from `document` (an EDGAR filename) and `null_reason` is one of the SPEC
§2.5 codes when the value is null. Fields marked `derived=True` are computed downstream from other
fields or data (never asked of the model). The catalog is the single source for the JSON schemas
sent to Claude, the `terms` table field names, the data appendix columns and DATA_DICTIONARY.md.
"""

from __future__ import annotations

from dataclasses import dataclass

SCHEMA_VERSION = "2026-12-02.1"
NULL_REASONS = ("not_disclosed", "redacted", "not_found", "ambiguous", "pending_filing")
PRIMARY_TYPES = {
    "A": "Equity line / SEPA / committed equity facility, incl. pre-paid advance",
    "B": "Common equity and warrant deal",
    "C": "Convertible note / debenture",
    "D": "Convertible preferred",
    "E": "SPAC IPO",
    "F": "De-SPAC and attached financing",
    "G": "Other structured",
}
SUB_TYPES = {
    "A": ["eloc", "ppa", "eloc_with_ppa"],
    "B": ["B1_pipe", "B2_registered_direct", "B3_best_efforts_public", "B4_firm_commitment_follow_on",
          "B5_cmpo_overnight", "B6_warrant_inducement", "B7_atm"],
    "C": ["convertible_note"], "D": ["convertible_preferred"], "E": ["spac_ipo"], "F": ["de_spac"],
    "G": ["secured_loan_equity_kicker", "mca", "exchange_3a9", "settlement_3a10", "debt_for_equity", "reg_s",
          "reg_a_plus", "dat_pipe", "other"],
}
RESET_TYPES = ["full_ratchet", "weighted_average", "mfn", "scheduled_reset", "reverse_split_reset",
               "purchase_price_reset"]


@dataclass(frozen=True)
class Field:
    name: str
    kind: str                 # number / integer / date / string / boolean / enum / list
    unit: str | None = None   # USD, shares, pct, days, months, years, per_share, ratio
    desc: str = ""
    enum: tuple[str, ...] | None = None
    derived: bool = False


def F(name, kind, unit=None, desc="", enum=None, derived=False) -> Field:  # noqa: N802
    return Field(name, kind, unit, desc, tuple(enum) if enum else None, derived)


COMMON: list[Field] = [
    F("announcement_date", "date", desc="First public disclosure (press release or 8-K/6-K)"),
    F("signing_date", "date", desc="Date the definitive agreement was signed"),
    F("pricing_date", "date"),
    F("closing_date", "date", desc="Closing of the first or only tranche"),
    F("termination_date", "date"),
    F("shareholder_approval_date", "date"),
    F("registration_effective_date", "date", desc="Effectiveness of the resale or offering registration"),
    F("sub_type", "enum", enum=[s for v in SUB_TYPES.values() for s in v]),
    F("gross_proceeds_usd", "number", "USD", "Gross at closing incl. price paid for pre-funded warrants (SPEC §3.4)"),
    F("net_proceeds_usd", "number", "USD"),
    F("use_of_proceeds", "string"),
    F("currency", "string", desc="ISO currency of the deal terms"),
    F("placement_agents", "list", desc="Each {name, sub_role: lead/co/bookrunner/co-manager}"),
    F("issuer_counsel", "list"), F("investor_counsel", "list"), F("agent_counsel", "list"),
    F("investors", "list", desc="Each {name, allocation_usd, allocation_shares}; empty if undisclosed"),
    F("insider_participation", "boolean"),
    F("lock_up_days", "integer", "days"),
    F("upsized", "boolean"),
    F("shareholder_approval_required", "boolean", desc="Nasdaq 5635(d) / NYSE American 713 approval needed"),
    F("beneficial_ownership_cap_pct", "number", "pct", "e.g. 4.99 / 9.99"),
    F("trading_day_definition", "string", desc="Verbatim definition of Trading Day (SPEC §12.3, 23/5 trading)"),
    F("vwap_session_definition", "string", desc="Source and session of VWAP as defined"),
    F("price_reference_definitions", "string", desc="Closing Price / Minimum Price / NOCP definitions"),
    # Flags computed downstream from terms, listing and filing history (SPEC §3.3 flags):
    F("flag_variable_price", "boolean", derived=True), F("flag_reset_types", "list", derived=True),
    F("flag_zero_price_or_alt_cashless", "boolean", derived=True),
    F("flag_baby_shelf_constrained", "boolean", derived=True), F("flag_going_concern", "boolean", derived=True),
    F("flag_deficiency_prior_12m", "boolean", derived=True), F("flag_reverse_split_pm12m", "boolean", derived=True),
    F("flag_fpi", "boolean", derived=True), F("flag_china_hk", "boolean", derived=True),
    F("flag_serial_issuer", "boolean", derived=True), F("flag_priced_at_minimum_price", "boolean", derived=True),
]

WARRANT_LEG: list[Field] = [
    F("series", "string", desc="A, B, C, placement agent, pre-funded ..."),
    F("shares", "number", "shares"), F("exercise_price", "number", "per_share"),
    F("term_years", "number", "years"), F("expiration_date", "date"),
    F("exercisable_from", "string", desc="Date or condition (e.g. upon shareholder approval)"),
    F("reset_features", "list", desc=f"Subset of {RESET_TYPES}, plus verbatim description"),
    F("alternate_cashless", "boolean"), F("zero_price_option", "boolean"),
]

TYPES: dict[str, list[Field]] = {
    "A": [
        F("commitment_usd", "number", "USD"), F("term_months", "number", "months"),
        F("purchase_price_formula", "string", desc="Verbatim pricing mechanics"),
        F("discount_pct", "number", "pct"), F("vwap_reference", "string", desc="e.g. lowest daily VWAP over 3 days"),
        F("pricing_period_days", "integer", "days"), F("max_purchase_pct_adv", "number", "pct"),
        F("max_purchase_usd", "number", "USD"),
        F("commitment_fee_usd", "number", "USD"), F("commitment_fee_shares", "number", "shares"),
        F("commitment_fee_pct", "number", "pct"), F("structuring_fee_usd", "number", "USD"),
        F("legal_fee_reimbursement_usd", "number", "USD"), F("floor_price", "number", "per_share"),
        F("exchange_cap_shares", "number", "shares"), F("exchange_cap_approval_sought", "boolean"),
        F("resale_registration_form", "string"), F("resale_filed_date", "date"),
        F("resale_shares_registered", "number", "shares"), F("resale_effective_date", "date"),
        F("ppa_advance_usd", "number", "USD"), F("ppa_oid_pct", "number", "pct"),
        F("ppa_interest_pct", "number", "pct"), F("ppa_maturity_date", "date"),
        F("ppa_conversion_formula", "string"), F("ppa_floor_price", "number", "per_share"),
        F("ppa_monthly_payment_triggers", "string"), F("ppa_security", "string"),
    ],
    "B": [
        F("price_per_share", "number", "per_share"), F("price_per_unit", "number", "per_share"),
        F("common_shares", "number", "shares"), F("prefunded_warrants", "number", "shares"),
        F("prefunded_exercise_price", "number", "per_share"),
        F("warrant_legs", "list", desc="Each leg per WARRANT_LEG"),
        F("total_warrant_coverage_pct", "number", "pct", derived=True),
        F("agent_cash_fee_pct", "number", "pct"), F("agent_cash_fee_usd", "number", "USD"),
        F("agent_warrants_pct", "number", "pct"), F("agent_warrant_exercise_price", "number", "per_share"),
        F("agent_expense_reimbursement_usd", "number", "USD"),
        F("inducement_existing_warrants", "number", "shares", "B6: existing warrants exercised"),
        F("inducement_reduced_exercise_price", "number", "per_share"),
        F("atm_program_size_usd", "number", "USD"), F("atm_commission_pct", "number", "pct"),
    ],
    "C": [
        F("principal_usd", "number", "USD"), F("purchase_price_usd", "number", "USD", "Cash funded"),
        F("oid_pct", "number", "pct"), F("coupon_pct", "number", "pct"),
        F("coupon_type", "enum", enum=["cash", "pik", "cash_or_pik", "none"]), F("maturity_date", "date"),
        F("conversion_price_fixed", "number", "per_share"),
        F("conversion_price_formula", "string", desc="Variable / alternate conversion, verbatim"),
        F("conversion_discount_pct", "number", "pct"), F("conversion_lookback_days", "integer", "days"),
        F("floor_price", "number", "per_share"), F("amortization_schedule", "string"),
        F("amortization_start_date", "date"), F("pay_in_shares", "string"),
        F("redemption_premium_pct", "number", "pct"),
        F("security", "enum", enum=["unsecured", "secured", "senior_secured"]), F("guarantees", "boolean"),
        F("events_of_default", "string"), F("default_interest_pct", "number", "pct"),
        F("mandatory_default_amount_pct", "number", "pct"), F("ratchet_mfn", "string"),
        F("warrant_legs", "list"), F("commitment_shares", "number", "shares"),
        F("tranches", "list", desc="Each {amount_usd, condition, funded_date}"), F("closing_conditions", "string"),
    ],
    "D": [
        F("series_name", "string"), F("stated_value", "number", "per_share"), F("preferred_shares", "number", "shares"),
        F("purchase_price_usd", "number", "USD"), F("oid_pct", "number", "pct"),
        F("dividend_rate_pct", "number", "pct"), F("dividend_type", "enum", enum=["cash", "pik", "accreting", "none"]),
        F("conversion_price", "number", "per_share"), F("conversion_formula", "string"),
        F("variable_conversion", "boolean"), F("redemption_rights", "string"),
        F("redemption_premium_pct", "number", "pct"), F("liquidation_preference", "string"),
        F("voting_rights", "string"), F("warrant_legs", "list"), F("triggers", "string"),
        F("certificate_of_designations_exhibit", "string"),
    ],
    "E": [
        F("units_base", "number", "shares"), F("units_overallotment_exercised", "number", "shares"),
        F("unit_price", "number", "per_share"), F("trust_per_unit", "number", "per_share"),
        F("warrants_per_unit", "number", "ratio"), F("rights_per_unit", "number", "ratio"),
        F("sponsor", "string"), F("bookrunners", "list"), F("co_managers", "list"),
        F("deferred_underwriting_fee_usd", "number", "USD"), F("underwriter_counsel", "list"),
        F("auditor", "string"), F("exchange", "string"), F("target_focus", "string"),
        F("months_to_deadline", "number", "months"), F("extension_mechanics", "string"),
    ],
    "F": [
        F("bca_announced_date", "date"), F("bca_closed_date", "date"), F("bca_terminated_date", "date"),
        F("pre_money_ev_usd", "number", "USD"), F("minimum_cash_condition_usd", "number", "USD"),
        F("vote_date", "date"), F("shares_redeemed", "number", "shares"),
        F("public_shares_before_redemption", "number", "shares"),
        F("redemption_pct", "number", "pct", derived=True), F("cash_from_trust_usd", "number", "USD"),
        F("pipe_legs", "list", desc="Each {amount_usd, security}"),
        F("fpa_legs", "list", desc="Each {counterparty, shares, reset_price, prepayment_usd, shortfall_usd, "
                                   "settlement_adjustment_per_share, maturity_date, vwap_triggers}"),
        F("non_redemption_legs", "list", desc="Each {investor, shares, sponsor_shares_transferred}"),
        F("backstop_legs", "list"), F("eloc_at_close", "list"),
        F("financial_advisors", "list"), F("capital_markets_advisors", "list"),
        F("spac_counsel", "list"), F("target_counsel", "list"),
    ],
    "G": [
        F("amount_usd", "number", "USD"), F("consideration", "string"), F("shares_issued", "number", "shares"),
        F("digital_asset", "string", desc="DAT: token and amount contributed or purchased"),
        F("court_or_exemption", "string", desc="3(a)(9) / 3(a)(10) / Reg S / Reg A+ details"),
        F("warrant_legs", "list"),
    ],
}


def fields_for(primary_type: str, include_derived: bool = False) -> list[Field]:
    if primary_type not in TYPES:
        raise KeyError(f"unknown primary type {primary_type!r}")
    out = [f for f in COMMON + TYPES[primary_type] if include_derived or not f.derived]
    names = [f.name for f in out]
    dupes = {n for n in names if names.count(n) > 1}
    if dupes:
        raise ValueError(f"duplicate fields for {primary_type}: {dupes}")
    return out


def _value_schema(f: Field) -> dict:
    t = {"number": {"type": ["number", "null"]}, "integer": {"type": ["integer", "null"]},
         "date": {"type": ["string", "null"], "format": "date"}, "string": {"type": ["string", "null"]},
         "boolean": {"type": ["boolean", "null"]}, "list": {"type": ["array", "null"]}}.get(f.kind)
    if f.kind == "enum":
        t = {"type": ["string", "null"], "enum": list(f.enum or ()) + [None]}
    return t  # type: ignore[return-value]


def json_schema(primary_type: str) -> dict:
    """JSON schema for one extraction call: every field is an Extracted object."""
    props = {}
    for f in fields_for(primary_type):
        props[f.name] = {
            "type": "object",
            "description": f.desc or f.name,
            "properties": {
                "value": _value_schema(f),
                "unit": {"type": ["string", "null"]},
                "quote": {"type": ["string", "null"], "description": "Verbatim supporting text"},
                "document": {"type": ["string", "null"], "description": "EDGAR filename the quote is from"},
                "locator": {"type": ["string", "null"], "description": "Section / paragraph / table locator"},
                "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                "null_reason": {"type": ["string", "null"], "enum": list(NULL_REASONS) + [None]},
            },
            "required": ["value", "quote", "document", "confidence", "null_reason"],
            "additionalProperties": False,
        }
    return {"$schema": "https://json-schema.org/draft/2020-12/schema",
            "title": f"pipereport extraction, type {primary_type} ({PRIMARY_TYPES[primary_type]})",
            "$comment": f"schema_version {SCHEMA_VERSION}",
            "type": "object", "properties": props, "required": list(props), "additionalProperties": False}
