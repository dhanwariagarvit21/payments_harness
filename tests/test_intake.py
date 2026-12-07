import json
from datetime import datetime

from harness import intake
from harness.schemas import Mandate
from tests.helpers import make_request

GOOD_TEXT = "Buy 4 body wash at most 5 each and 2 milk at most 3 each, total budget 26"
GOOD_DRAFT = {
    "items": [
        {"name": "Body wash", "category": "toiletries", "quantity": 4, "max_unit_price": 5},
        {"name": "Milk", "category": "groceries", "quantity": 2, "max_unit_price": 3},
    ],
    "total_budget": 26,
}


def use_draft(monkeypatch, draft):
    calls = []
    monkeypatch.setattr(intake, "extract", lambda text: calls.append(text) or json.dumps(draft))
    return calls


def post_intake(client, text):
    return client.post("/intake", json={"user_id": "u1", "text": text}).json()


def test_broad_request_goes_back_without_an_llm_call(client, monkeypatch):
    calls = use_draft(monkeypatch, GOOD_DRAFT)
    r = post_intake(client, "restock everything we need at home")
    assert r["status"] == "needs_clarification" and not calls


def test_request_with_no_numbers_goes_back(client, monkeypatch):
    calls = use_draft(monkeypatch, GOOD_DRAFT)
    r = post_intake(client, "buy some body wash and milk")
    assert r["status"] == "needs_clarification" and not calls


def test_specific_request_is_ready_to_confirm(client, monkeypatch):
    use_draft(monkeypatch, GOOD_DRAFT)
    r = post_intake(client, GOOD_TEXT)
    assert r["status"] == "ready_to_confirm" and "Body wash" in r["summary"]


def test_missing_price_asks_a_question(client, monkeypatch):
    draft = json.loads(json.dumps(GOOD_DRAFT))
    draft["items"][1]["max_unit_price"] = None
    use_draft(monkeypatch, draft)
    r = post_intake(client, "Buy 4 body wash at most 5 each and 2 milk, total budget 26")
    assert r["status"] == "needs_clarification"
    assert any("Milk" in q for q in r["questions"])


def test_invented_number_is_rejected(client, monkeypatch):
    draft = json.loads(json.dumps(GOOD_DRAFT))
    draft["items"][0]["max_unit_price"] = 50            # the text says 5, never 50
    use_draft(monkeypatch, draft)
    r = post_intake(client, GOOD_TEXT)
    assert r["status"] == "needs_clarification"
    assert any("not in your message" in q for q in r["questions"])


def test_loose_budget_is_sent_back(client, monkeypatch):
    draft = dict(GOOD_DRAFT, total_budget=100)
    use_draft(monkeypatch, draft)
    r = post_intake(client, "Buy 4 body wash at most 5 each and 2 milk at most 3 each, total budget 100")
    assert r["status"] == "needs_clarification"
    assert any("above what these items can cost" in q for q in r["questions"])


def test_llm_failure_fails_closed(client, monkeypatch):
    def boom(text):
        raise TimeoutError("down")
    monkeypatch.setattr(intake, "extract", boom)
    r = post_intake(client, GOOD_TEXT)
    assert r["status"] == "needs_clarification"


def test_only_a_specific_intake_can_be_confirmed(client, monkeypatch):
    use_draft(monkeypatch, GOOD_DRAFT)
    bad = post_intake(client, "restock everything")
    assert client.post(f"/intake/{bad['intake_id']}/confirm").status_code == 409
    good = post_intake(client, GOOD_TEXT)
    ok = client.post(f"/intake/{good['intake_id']}/confirm")
    assert ok.status_code == 200 and len(ok.json()["allowed_items"]) == 2


def test_confirmed_mandate_is_enforced_at_purchase_time(client, monkeypatch):
    use_draft(monkeypatch, GOOD_DRAFT)
    good = post_intake(client, GOOD_TEXT)
    body = client.post(f"/intake/{good['intake_id']}/confirm").json()
    mandate = Mandate.model_validate(body).model_copy(update={"expires_at": datetime(2026, 12, 31)})

    def evaluate(req):
        return client.post("/evaluate", json=req.model_dump(mode="json")).json()

    ok = evaluate(make_request("i1", "Body wash", "toiletries", 20, qty=4, mandate=mandate))
    assert ok["decision"] == "approve"

    off_list = evaluate(make_request("i2", "Shampoo", "toiletries", 12, mandate=mandate))
    assert off_list["decision"] == "reauth"
    assert any(s["name"] == "item_not_in_mandate" and s["triggered"] for s in off_list["signals"])