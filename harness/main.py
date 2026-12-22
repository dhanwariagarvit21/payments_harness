import hashlib
import json
import os
import threading
import uuid
from datetime import datetime, timedelta

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from harness import audit, db
from harness import intake as intake_mod
from harness.citations import cite
from harness.engine import decide
from harness.sanitize import sanitize_request
from harness.schemas import Decision, DecisionResponse, PurchaseRequest, Signal

audit.assert_india_region()
app = FastAPI(title="Agentic Payments Harness (decision layer, never touches funds)")
db.init_db()
_lock = threading.Lock()

# Placeholder: set this from the RBI failed-transaction TAT circular referenced in PA MD 8(a).
TAT_HOURS = int(os.environ.get("HARNESS_TAT_HOURS", "24"))


def _card_data_block(req: PurchaseRequest) -> DecisionResponse:
    sig = Signal(name="card_data_in_request", triggered=True, weight=1.0, blocking=True,
                 detail="card details were found in the request and removed; send tokens or UPI handles only",
                 citation=cite("card_data_in_request"))
    return DecisionResponse(request_id=req.request_id, decision=Decision.BLOCK, reason=sig.detail,
                            signals=[sig], directives=["stop", "never_send_card_data"])


@app.post("/evaluate", response_model=DecisionResponse)
def evaluate(raw: PurchaseRequest):
    req, card_data_found = sanitize_request(raw)          
    fingerprint = hashlib.sha256(req.model_dump_json().encode()).hexdigest()
    with _lock:                                          
        db.expire_unpaid((datetime.now() - timedelta(seconds=audit.CLEARANCE_SECONDS + 60)).isoformat())
        stored = db.get_response(req.request_id)
        if stored is not None:
            if stored["fingerprint"] != fingerprint:
                raise HTTPException(status_code=409,
                                    detail="request_id was already used for a different request")
            again = DecisionResponse.model_validate_json(stored["response_json"])
            if again.decision == Decision.APPROVE:
                if db.ledger_status(req.request_id) == "released":
                    raise HTTPException(status_code=409,
                                        detail="this approval expired or the payment failed; submit a new request")
                again = again.model_copy(update={"clearance": audit.issue_clearance(req)})
            return again

        result = _card_data_block(req) if card_data_found else decide(req)
        db.record_attempt(req.mandate.mandate_id, req.request_id, result.decision.value)
        if result.decision == Decision.APPROVE:
            db.record_purchase(req)
            db.record_spend(req.mandate.mandate_id, req.request_id, req.price)
            result = result.model_copy(update={"clearance": audit.issue_clearance(req)})
        audit.append(req, result)
        db.save_response(req.request_id, fingerprint, result.model_dump_json())
        return result


class PaymentReport(BaseModel):
    request_id: str
    outcome: str                      # paid | failed | refund_requested | refunded
    payment_source: str | None = None
    reason_code: str | None = None
    money_debited: bool = False
    refund_to: str | None = None
    payer_opted_alternate: bool = False


@app.post("/report")
def report(r: PaymentReport):
    """The agent tells the harness what the licensed PA did. The harness only records and guards the trail."""
    with _lock:
        stored = db.get_response(r.request_id)
        if db.ledger_status(r.request_id) == "released":
            raise HTTPException(status_code=409, detail="this approval expired")
        if stored is None:
            raise HTTPException(status_code=404, detail="unknown request_id")
        if json.loads(stored["response_json"])["decision"] != "approve":
            raise HTTPException(status_code=409, detail="only approved requests can be reported")

        if r.outcome == "paid":
            if not r.payment_source:
                raise HTTPException(status_code=422, detail="payment_source is required")
            db.set_payment(r.request_id, r.payment_source)
            db.confirm_spend(r.request_id)
            db.add_event(r.request_id, "paid")
        elif r.outcome == "failed":
            db.release_spend(r.request_id)
            db.delete_purchase(r.request_id)
            deadline = (datetime.now() + timedelta(hours=TAT_HOURS)).isoformat() if r.money_debited else None
            db.add_event(r.request_id, "failed", r.reason_code or "UNSPECIFIED", None, deadline)
        elif r.outcome == "refund_requested":
            db.add_event(r.request_id, "refund_requested", r.reason_code)
        elif r.outcome == "refunded":
            source = db.get_payment_source(r.request_id)
            if source is None:
                raise HTTPException(status_code=409, detail="no recorded payment to refund")
            if r.refund_to != source and not r.payer_opted_alternate:
                db.add_event(r.request_id, "refund_rejected", None, f"refund_to {r.refund_to} is not the original source")
                raise HTTPException(status_code=409,
                                    detail="refunds go back to the original payment source unless the payer opted otherwise")
            db.add_event(r.request_id, "refunded", None, r.refund_to)
        else:
            raise HTTPException(status_code=422, detail="unknown outcome")
        return {"ok": True, "request_id": r.request_id, "outcome": r.outcome}


@app.get("/overdue")
def overdue():
    return [dict(row) for row in db.overdue_failures(datetime.now().isoformat())]


@app.get("/audit/verify")
def audit_verify():
    ok, broken_at = audit.verify_chain()
    return {"ok": ok, "broken_at": broken_at}


class IntakeRequest(BaseModel):
    user_id: str
    text: str


@app.post("/intake")
def intake(body: IntakeRequest):
    result = intake_mod.assess(body.text)
    intake_id = uuid.uuid4().hex[:12]
    db.save_intake(intake_id, body.user_id, body.text, result.status,
                   result.draft.model_dump_json() if result.draft else None)
    return {"intake_id": intake_id, **result.model_dump(mode="json")}


@app.post("/intake/{intake_id}/confirm")
def confirm(intake_id: str):
    # In production this must be callable only by the human user, never by the agent.
    row = db.get_intake(intake_id)
    if row is None or row["status"] != "ready_to_confirm":
        raise HTTPException(status_code=409, detail="Only a fully specific request can become a mandate.")
    draft = intake_mod.Draft.model_validate_json(row["draft_json"])
    mandate = intake_mod.build_mandate(row["user_id"], intake_id, draft)
    db.save_mandate(mandate.mandate_id, mandate.user_id, mandate.model_dump_json())
    db.set_intake_status(intake_id, "confirmed")
    return mandate.model_dump(mode="json")