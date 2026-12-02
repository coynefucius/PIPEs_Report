"""All-in cost of capital ("effective discount", SPEC §10.3), dilution, and market-cap buckets.

Effective discount, per deal:
    market value sold  MV = base price x (common shares + pre-funded warrant shares)
    gross proceeds     G  = price x common + (price - pre-funded exercise price) x pre-funded   (SPEC §3.4)
    value given up        = (MV - G)                       price discount
                          + cash fees + reimbursed expenses
                          + Black-Scholes value of investor warrants
                          + Black-Scholes value of agent warrants
    effective discount    = value given up / MV
Warrants are valued at the base price on the pricing date with the curve rate for their term. Because
Black-Scholes understates reset and alternate-cashless warrants, deals with those features carry a
`understated_by_reset_features` flag and the report says so.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .options import bs_call


@dataclass(frozen=True)
class WarrantLeg:
    shares: float
    strike: float
    years: float
    has_reset: bool = False
    alternate_cashless: bool = False


@dataclass
class EffectiveDiscount:
    market_value: float
    gross_proceeds: float
    price_discount_usd: float
    fees_usd: float
    investor_warrant_value_usd: float
    agent_warrant_value_usd: float
    total_cost_usd: float
    effective_discount: float          # share of market value given up
    components_pct: dict[str, float] = field(default_factory=dict)
    flags: list[str] = field(default_factory=list)


def effective_discount(*, base_price: float, offer_price: float, common_shares: float,
                       prefunded_shares: float = 0.0, prefunded_exercise: float = 0.0,
                       investor_warrants: list[WarrantLeg] = (), agent_warrants: list[WarrantLeg] = (),
                       cash_fee_pct: float = 0.0, other_fees_usd: float = 0.0,
                       vol: float, rate_for_years) -> EffectiveDiscount:
    """`rate_for_years(years) -> continuous rate`; `cash_fee_pct` is a share of gross proceeds (0.07 = 7%)."""
    if base_price <= 0:
        raise ValueError("base price must be positive")
    shares_eq = common_shares + prefunded_shares
    mv = base_price * shares_eq
    gross = offer_price * common_shares + (offer_price - prefunded_exercise) * prefunded_shares
    fees = cash_fee_pct * gross + other_fees_usd

    def value(legs: list[WarrantLeg]) -> float:
        return sum(l.shares * bs_call(base_price, l.strike, l.years, rate_for_years(l.years), vol) for l in legs)

    inv, agt = value(list(investor_warrants)), value(list(agent_warrants))
    price_disc = mv - gross
    total = price_disc + fees + inv + agt
    res = EffectiveDiscount(mv, gross, price_disc, fees, inv, agt, total, total / mv if mv else 0.0)
    if mv:
        res.components_pct = {"price_discount": price_disc / mv, "fees": fees / mv,
                              "investor_warrants": inv / mv, "agent_warrants": agt / mv}
    if any(l.has_reset or l.alternate_cashless for l in list(investor_warrants) + list(agent_warrants)):
        res.flags.append("understated_by_reset_features")
    return res


@dataclass
class Dilution:
    issued_pct: float
    issuable_pct: float
    total_pct: float
    fully_diluted_pct: float


def dilution(*, pre_deal_outstanding: float, issued_common: float, prefunded: float = 0.0,
             warrant_shares: float = 0.0, conversion_shares: float = 0.0) -> Dilution:
    """Shares issued and issuable as % of pre-deal outstanding (SPEC §10.4).

    Issuable = pre-funded + warrant + conversion shares. Variable-price conversion shares must be
    computed by the caller at a stated price (floor or current) and labeled as such.
    """
    if pre_deal_outstanding <= 0:
        raise ValueError("pre-deal shares outstanding must be positive")
    issuable = prefunded + warrant_shares + conversion_shares
    total = issued_common + issuable
    return Dilution(issued_common / pre_deal_outstanding, issuable / pre_deal_outstanding,
                    total / pre_deal_outstanding, total / (pre_deal_outstanding + total))


def market_cap_bucket(market_cap: float | None, buckets: dict[str, list]) -> str | None:
    """Bucket per config `scope.market_cap_buckets_usd` (lower bound inclusive, upper exclusive)."""
    if market_cap is None:
        return None
    for name, (lo, hi) in buckets.items():
        if market_cap >= lo and (hi is None or market_cap < hi):
            return name
    return None
