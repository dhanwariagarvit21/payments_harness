from harness import db
from harness.checks import (
    check_frequency, check_new_item, check_quantity_drop, check_quantity_spike, check_rarity,
)
from harness.citations import cite
from harness.llm_match import check_item_match
from harness.schemas import Decision, DecisionResponse, PurchaseRequest, Signal
from harness.stages import STAGE1, STAGE2, STAGE3, STAGE4_COMPLIANCE, STAGE4_RISK
from harness.textutil import tokens

REAUTH_THRESHOLD = 1.0
MAX_FAILED_ATTEMPTS = 3

BEHAVIOR_CHECKS = [check_new_item, check_quantity_spike, check_quantity_drop,
                   check_frequency, check_rarity]
BEHAVIOR_SIGNALS = {"new_category", "new_item", "quantity_spike", "quantity_drop",
                    "purchase_frequency", "rare_item"}


def explicitness(req: PurchaseRequest) -> float:
    """How much of this purchase the user already spelled out: 0 = nothing, 1 = all of it."""
    for a in req.mandate.allowed_items:
        if a.category == req.category and tokens(a.name) <= tokens(req.item):
            within = req.quantity <= a.quantity and req.price / req.quantity <= a.max_unit_price
            return 1.0 if within else 0.0
    if tokens(req.item) and tokens(req.item) <= tokens(req.user_query):
        return 0.5
    return 0.0


def _discount(s: Signal, k: float) -> Signal:
    if k > 0 and s.triggered and s.name in BEHAVIOR_SIGNALS:
        return s.model_copy(update={
            "weight": s.weight * (1 - k),
            "detail": f"{s.detail} [weight cut {k:.0%}: the user asked for this]"})
    return s


def _score(signals) -> float:
    return sum(s.weight for s in signals if s.triggered)


def _directives(req: PurchaseRequest, decision: Decision) -> list[str]:
    """Instructions for the agent. The harness never sees device authentication or moves money."""
    if decision == Decision.APPROVE:
        d = [f"pay_only_via:{req.payee.pa_id}", "attach_clearance"]
        if req.payment_kind == "ad_hoc":
            d.append("step_up:device_auth")       # the agent gets this inside the PA's own flow
        return d
    if decision == Decision.REAUTH:
        return ["ask_user_to_confirm"]
    return ["stop"]


def _respond(req, decision, reason, signals) -> DecisionResponse:
    signals = [s.model_copy(update={"citation": cite(s.name)}) for s in signals]
    return DecisionResponse(request_id=req.request_id, decision=decision, reason=reason,
                            signals=signals, directives=_directives(req, decision))


def decide(req: PurchaseRequest) -> DecisionResponse:
    failed = db.failed_attempts(req.mandate.mandate_id)
    if failed >= MAX_FAILED_ATTEMPTS:
        sig = Signal(name="too_many_attempts", triggered=True, weight=1.0, blocking=True,
                     detail=f"{failed} failed attempts under mandate {req.mandate.mandate_id}")
        return _respond(req, Decision.BLOCK, sig.detail, [sig])

    # Stages 1-3 and the cross-border part of 4: deterministic and cheap
    signals = [check(req) for stage in (STAGE1, STAGE2, STAGE3, STAGE4_COMPLIANCE) for check in stage]
    blockers = [s for s in signals if s.triggered and s.blocking]
    if blockers:
        return _respond(req, Decision.BLOCK, "; ".join(b.detail for b in blockers), signals)

    # Stage 4 risk wrapper: behavior (discounted by explicit intent), device posture, then the LLM
    k = explicitness(req)
    signals += [_discount(check(req), k) for check in BEHAVIOR_CHECKS + STAGE4_RISK]
    if _score(signals) < REAUTH_THRESHOLD:             # only pay for the model when it can matter
        signals.append(check_item_match(req))

    if _score(signals) >= REAUTH_THRESHOLD:
        reason = "; ".join(s.detail for s in signals if s.triggered)
        return _respond(req, Decision.REAUTH, reason, signals)
    return _respond(req, Decision.APPROVE, "no signals triggered", signals)