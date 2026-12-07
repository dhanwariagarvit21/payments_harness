from fastapi import FastAPI
from harness import db
from harness.engine import decide
from harness.schemas import Decision, DecisionResponse, PurchaseRequest
from mock_bank.bank import charge
import uuid
from fastapi import HTTPException
from pydantic import BaseModel
from harness import intake as intake_mod

app = FastAPI(title="Agentic Payments Harness")
db.init_db()

@app.post("/evaluate", response_model=DecisionResponse)
def evaluate(req: PurchaseRequest):
    mandate_id = getattr(req.mandate, "mandate_id", "default")
    result = decide(req)
    db.record_attempt(mandate_id, req.request_id, result.decision.value)
    if result.decision == Decision.APPROVE:
        charge(req.user_id, req.price, req.request_id)
        db.record_purchase(req)
        db.record_spend(mandate_id, req.request_id, req.price)
    return result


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
