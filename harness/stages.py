from harness import db
from harness.checks import (
    check_budget, check_category, check_expiry, check_price_limit,
)
from harness.schemas import PurchaseRequest, Signal
from harness.textutil import tokens

CROSS_BORDER_CAP_INR = 2_500_000          # PA MD 11(d): Rs 25 lakh per transaction
ROUTES = {"escrow", "inca", "oca", "merchant_account"}


def _blocking(name: str, problems: list[str], ok: str) -> Signal:
    return Signal(name=name, triggered=bool(problems), weight=1.0, blocking=True,
                  detail="; ".join(problems) if problems else ok)


def check_allowed_item(req: PurchaseRequest) -> Signal:
    allowed = req.mandate.allowed_items
    if not allowed:
        return Signal(name="item_not_in_mandate", triggered=False, weight=0.0,
                      detail="mandate has no item list")

    wanted = tokens(req.item)
    for allowed_item in allowed:
        if (allowed_item.category == req.category
                and tokens(allowed_item.name) <= wanted):
            unit = req.price / req.quantity
            over = req.quantity > allowed_item.quantity or unit > allowed_item.max_unit_price
            return Signal(name="item_not_in_mandate", triggered=over, weight=1.0,
                          detail=(f"{req.quantity} at {unit:g} each vs mandate: up to "
                                  f"{allowed_item.quantity} at {allowed_item.max_unit_price:g} each"))

    return Signal(name="item_not_in_mandate", triggered=True, weight=1.0,
                  detail=f"'{req.item}' is not on the mandate's item list")


# ---- Stage 1: consent, spend policy, fee transparency
def check_fee_transparency(req: PurchaseRequest) -> Signal:
    if not req.charges:
        return Signal(name="fees_not_itemized", triggered=False, weight=0.0,
                      detail="no itemized charges supplied")
    total = round(sum(c.amount for c in req.charges), 2)
    return Signal(name="fees_not_itemized", triggered=abs(total - req.price) > 0.01, weight=1.0,
                  detail=f"itemized charges add up to {total:g} but the amount to authorise is {req.price:g}")


# ---- Stage 2: payee and PG boundary (the harness never holds funds, so it verifies where funds would go)
def check_payee_authorised(req: PurchaseRequest) -> Signal:
    p = req.payee
    problems = []
    if not p.merchant_id:
        problems.append("merchant ID missing")
    if not p.mcc:
        problems.append("merchant category code missing")
    if not db.is_authorised_pa(p.pa_id):
        problems.append(f"'{p.pa_id}' is not on the authorised payment aggregator list")
    return _blocking("payee_not_authorised", problems, f"payee routed through authorised PA '{p.pa_id}'")


def check_fund_routing(req: PurchaseRequest) -> Signal:
    bad = req.payee.routing not in ROUTES
    problems = [f"routing '{req.payee.routing}' is not one of {sorted(ROUTES)}"] if bad else []
    return _blocking("funds_routing_unverified", problems, f"funds route via {req.payee.routing}")


def check_marketplace_seller(req: PurchaseRequest) -> Signal:
    p = req.payee
    bad = p.is_marketplace and p.seller_onboarded is not True
    problems = ["marketplace seller is not confirmed as onboarded"] if bad else []
    return _blocking("marketplace_seller_not_onboarded", problems, "no un-onboarded marketplace seller")


# ---- Stage 3: rail classifier and credentials (card data itself is scrubbed in sanitize.py)
def check_atm_pin(req: PurchaseRequest) -> Signal:
    uses_pin = any("atm" in f.lower() and "pin" in f.lower() for f in req.auth_factors)
    bad = req.rail == "card" and req.card_not_present and uses_pin
    problems = ["ATM PIN offered as an authentication factor for a card-not-present payment"] if bad else []
    return _blocking("atm_pin_for_cnp", problems, "no ATM PIN factor on a card-not-present payment")


def check_recurring(req: PurchaseRequest) -> Signal:
    if req.payment_kind != "recurring":
        return Signal(name="recurring_mandate_invalid", triggered=False, weight=0.0,
                      detail="not a recurring payment", blocking=True)
    problems = []
    if not req.umn:
        problems.append("no active mandate reference (UMN)")
    if req.pre_debit_notice_hours is None or req.pre_debit_notice_hours < 24:
        problems.append("pre-debit notice of at least 24 hours not confirmed")
    return _blocking("recurring_mandate_invalid", problems, "mandate reference and pre-debit notice confirmed")


# ---- Stage 4: cross-border and risk wrapper
def check_cross_border(req: PurchaseRequest) -> Signal:
    if not req.cross_border:
        return Signal(name="cross_border_violation", triggered=False, weight=0.0,
                      detail="domestic payment", blocking=True)
    problems = []
    if req.price > CROSS_BORDER_CAP_INR:
        problems.append(f"{req.price:g} is above the per-transaction cross-border cap of {CROSS_BORDER_CAP_INR:,}")
    if req.small_ppi:
        problems.append("small prepaid instruments cannot be used for outward cross-border payments")
    if not req.cross_border_purpose or not req.invoice_ref:
        problems.append("purpose code and invoice reference are required for cross-border reporting")
    return _blocking("cross_border_violation", problems, "cross-border cap, instrument, and metadata are fine")


def check_device_posture(req: PurchaseRequest) -> Signal:
    return Signal(name="device_untrusted", triggered=req.device_trusted is False, weight=0.5,
                  detail="the device reported an untrusted posture")


STAGE1 = [check_price_limit, check_category, check_expiry, check_budget,
          check_fee_transparency, check_allowed_item]
STAGE2 = [check_payee_authorised, check_fund_routing, check_marketplace_seller]
STAGE3 = [check_atm_pin, check_recurring]
STAGE4_COMPLIANCE = [check_cross_border]
STAGE4_RISK = [check_device_posture]