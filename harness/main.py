import hashlib
import json
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from harness import audit, db
from harness import intake as intake_mod
from harness.citations import cite
from harness.engine import decide
from harness.sanitize import sanitize_request, scrub_text
from harness.schemas import Decision, DecisionResponse, PurchaseRequest, Signal

audit.assert_india_region()
audit.assert_signing_configured()   # fail at startup, not on the first approval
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


def _mandate_expired(req: PurchaseRequest) -> bool:
    expires = req.mandate.expires_at
    now = datetime.now(expires.tzinfo) if expires.tzinfo else datetime.now()
    return expires < now


def _without_clearance(resp: DecisionResponse, directive: str) -> DecisionResponse:
    directives = list(resp.directives)
    if directive not in directives:
        directives.append(directive)
    return resp.model_copy(update={"clearance": None, "directives": directives})


@app.post("/evaluate", response_model=DecisionResponse)
def evaluate(raw: PurchaseRequest):
    req, card_data_found = sanitize_request(raw)          # nothing downstream ever sees card data
    fingerprint = hashlib.sha256(req.model_dump_json().encode()).hexdigest()
    with _lock:                                           # one request at a time: no races
        stored = db.get_response(req.request_id)
        if stored is not None:
            if stored["fingerprint"] != fingerprint:
                raise HTTPException(status_code=409,
                                    detail="request_id was already used for a different request")
            again = DecisionResponse.model_validate_json(stored["response_json"])
            if again.decision != Decision.APPROVE:
                return again
            # A retry of an approved request may get a fresh clearance only
            # while the payment is still outstanding. Once any outcome has
            # been reported (paid/failed/refund...) or the mandate has
            # expired, reissuing would resurrect a spent approval: the
            # budget reservation may already be released or confirmed, so a
            # new clearance could pay again outside the mandate. Return the
            # stored decision with no clearance instead.
            if db.events_for(req.request_id):
                return _without_clearance(again, "clearance_not_reissued_after_report")
            if _mandate_expired(req):
                return _without_clearance(again, "clearance_not_reissued_mandate_expired")
            again = again.model_copy(update={"clearance": audit.issue_clearance(req)})
            audit.append(req, again)                      # reissues are part of the audit trail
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


REPORT_OUTCOMES = {"paid", "failed", "refund_requested", "refunded"}

# Legal /report transitions, keyed by current state. Anything else —
# repeats included — is a 409. Without this, re-reporting "paid" overwrote
# the recorded payment source and defeated the refund-source lock, and
# "failed" after "paid" released spend for a payment that had happened.
# A debited failure may still move to refund_requested/refunded (money was
# taken and must come back); a non-debited failure is terminal.
ALLOWED_TRANSITIONS = {
    "approved": {"paid", "failed"},
    "paid": {"refund_requested", "refunded"},
    "refund_requested": {"refunded"},
    "failed": {"refund_requested", "refunded"},
    "refunded": set(),
}


class PaymentReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(max_length=200)
    outcome: str                      # paid | failed | refund_requested | refunded
    payment_source: str | None = Field(default=None, max_length=200)
    reason_code: str | None = Field(default=None, max_length=200)
    money_debited: bool = False
    refund_to: str | None = Field(default=None, max_length=200)
    payer_opted_alternate: bool = False

    @field_validator("outcome", mode="before")
    @classmethod
    def _validate_outcome(cls, value):
        if isinstance(value, str):
            value = value.strip().lower()
        if value not in REPORT_OUTCOMES:
            raise ValueError(f"outcome must be one of {sorted(REPORT_OUTCOMES)}")
        return value


def _scrub(value: str | None) -> str | None:
    return scrub_text(value)[0] if value else value


def _report_state(request_id: str) -> str:
    # "refund_rejected" is an audit note about a refused attempt, not a state.
    states = [k for k in db.events_for(request_id) if k in REPORT_OUTCOMES]
    return states[-1] if states else "approved"


@app.post("/report")
def report(r: PaymentReport):
    """The agent tells the harness what the licensed PA did. The harness only records and guards the trail."""
    # Card data is scrubbed here too, before anything is stored: a PAN in
    # payment_source/refund_to must never land in the database.
    r = r.model_copy(update={
        "request_id": _scrub(r.request_id),
        "payment_source": _scrub(r.payment_source),
        "reason_code": _scrub(r.reason_code),
        "refund_to": _scrub(r.refund_to),
    })
    with _lock:
        stored = db.get_response(r.request_id)
        if stored is None:
            raise HTTPException(status_code=404, detail="unknown request_id")
        if json.loads(stored["response_json"])["decision"] != "approve":
            raise HTTPException(status_code=409, detail="only approved requests can be reported")

        state = _report_state(r.request_id)
        if r.outcome not in ALLOWED_TRANSITIONS[state]:
            raise HTTPException(
                status_code=409,
                detail=f"cannot report '{r.outcome}' for a request in state '{state}'")
        if state == "failed" and not db.failed_was_debited(r.request_id):
            raise HTTPException(
                status_code=409,
                detail="payment failed without a debit; there is nothing to refund")

        if r.outcome == "paid":
            if not r.payment_source:
                raise HTTPException(status_code=422, detail="payment_source is required")
            try:
                db.set_payment(r.request_id, r.payment_source)
            except sqlite3.IntegrityError:
                raise HTTPException(status_code=409,
                                    detail="payment source already recorded for this request")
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
                # Refund of a debited failure: no payment source was recorded,
                # so there is nothing to lock to — but the destination must
                # still be stated for the trail.
                if not r.refund_to:
                    raise HTTPException(status_code=422,
                                        detail="refund_to is required")
            elif r.refund_to != source:
                # payer_opted_alternate is agent-asserted, so on its own it
                # proves nothing about the payer's wishes. Alternate-source
                # refunds are honoured only when the operator explicitly
                # enables them (production should confirm with the human
                # out-of-band first); by default the lock is absolute.
                alternate_allowed = (
                    r.payer_opted_alternate
                    and os.environ.get("HARNESS_ALLOW_ALTERNATE_REFUND_SOURCE") == "1")
                if not alternate_allowed:
                    db.add_event(r.request_id, "refund_rejected", None,
                                 f"refund_to {r.refund_to} is not the original source")
                    raise HTTPException(
                        status_code=409,
                        detail="refunds go back to the original payment source")
            db.add_event(r.request_id, "refunded", None, r.refund_to)
        return {"ok": True, "request_id": r.request_id, "outcome": r.outcome,
                "state": r.outcome}


@app.get("/overdue")
def overdue():
    return [dict(row) for row in db.overdue_failures(datetime.now().isoformat())]


@app.get("/audit/verify")
def audit_verify():
    ok, broken_at = audit.verify_chain()
    return {"ok": ok, "broken_at": broken_at}


class IntakeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str = Field(max_length=200)
    text: str = Field(max_length=2000)


@app.post("/intake")
def intake(body: IntakeRequest):
    # Scrub before the text is stored or sent to the LLM: intake is free
    # text from the user and is exactly where a card number gets pasted.
    text, _ = scrub_text(body.text)
    user_id, _ = scrub_text(body.user_id)
    result = intake_mod.assess(text)
    intake_id = uuid.uuid4().hex[:12]
    db.save_intake(intake_id, user_id, text, result.status,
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
