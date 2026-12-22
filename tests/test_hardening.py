"""Regression tests for the security hardening pass: /report state machine,
clearance reissue rules, enum/field validation, card scrubbing on every
endpoint, and the LLM daily cap actually being enforced."""
import json
from datetime import datetime

import pytest
from pydantic import ValidationError

from harness import db, intake, llm_match
from harness.sanitize import scrub_text
from tests.helpers import make_mandate, make_request


def post(client, req):
    return client.post("/evaluate", json=req.model_dump(mode="json"))


def clean(rid, **extra):
    return make_request(rid, "ThinkPad T14", "electronics", 850, **extra)


def report(client, **body):
    return client.post("/report", json=body)


def approved(client, rid, **extra):
    res = post(client, clean(rid, **extra)).json()
    assert res["decision"] == "approve" and res["clearance"]
    return res


# ---- /report state machine

def test_paid_cannot_be_reported_twice_or_overwrite_source(client):
    approved(client, "h1")
    assert report(client, request_id="h1", outcome="paid",
                  payment_source="upi:a@bank").status_code == 200
    # The old exploit: re-report paid with an attacker source, then refund there.
    assert report(client, request_id="h1", outcome="paid",
                  payment_source="upi:attacker@bank").status_code == 409
    assert db.get_payment_source("h1") == "upi:a@bank"
    assert report(client, request_id="h1", outcome="refunded",
                  refund_to="upi:attacker@bank").status_code == 409
    assert report(client, request_id="h1", outcome="refunded",
                  refund_to="upi:a@bank").status_code == 200


def test_failed_after_paid_and_refunded_repeats_are_rejected(client):
    approved(client, "h2")
    report(client, request_id="h2", outcome="paid", payment_source="upi:a@bank")
    assert report(client, request_id="h2", outcome="failed",
                  reason_code="TIMEOUT").status_code == 409
    assert db.mandate_spent("m-h2") == 850          # spend was not released
    report(client, request_id="h2", outcome="refund_requested", reason_code="RETURN")
    assert report(client, request_id="h2", outcome="refund_requested").status_code == 409
    assert report(client, request_id="h2", outcome="refunded",
                  refund_to="upi:a@bank").status_code == 200
    assert report(client, request_id="h2", outcome="refunded",
                  refund_to="upi:a@bank").status_code == 409
    assert report(client, request_id="h2", outcome="paid",
                  payment_source="upi:a@bank").status_code == 409


def test_refund_before_payment_is_rejected(client):
    approved(client, "h3")
    assert report(client, request_id="h3", outcome="refunded",
                  refund_to="upi:a@bank").status_code == 409
    assert report(client, request_id="h3", outcome="refund_requested").status_code == 409


def test_debited_failure_can_be_refunded_but_plain_failure_is_terminal(client):
    approved(client, "h4")
    report(client, request_id="h4", outcome="failed", reason_code="TIMEOUT",
           money_debited=True)
    assert report(client, request_id="h4", outcome="refunded",
                  refund_to="upi:a@bank").status_code == 200

    approved(client, "h4b")
    report(client, request_id="h4b", outcome="failed", reason_code="BANK_DECLINED")
    assert report(client, request_id="h4b", outcome="refunded",
                  refund_to="upi:a@bank").status_code == 409
    assert report(client, request_id="h4b", outcome="paid",
                  payment_source="upi:a@bank").status_code == 409


def test_alternate_refund_source_needs_operator_opt_in(client, monkeypatch):
    approved(client, "h5")
    report(client, request_id="h5", outcome="paid", payment_source="upi:a@bank")
    # Agent-asserted consent alone is not enough...
    assert report(client, request_id="h5", outcome="refunded",
                  refund_to="upi:other@bank",
                  payer_opted_alternate=True).status_code == 409
    # ...until the operator explicitly enables alternate-source refunds.
    monkeypatch.setenv("HARNESS_ALLOW_ALTERNATE_REFUND_SOURCE", "1")
    assert report(client, request_id="h5", outcome="refunded",
                  refund_to="upi:other@bank",
                  payer_opted_alternate=True).status_code == 200


def test_unknown_outcome_is_a_validation_error(client):
    approved(client, "h6")
    assert report(client, request_id="h6", outcome="charged_back").status_code == 422


# ---- clearance reissue

def test_retry_before_report_gets_fresh_clearance_with_new_jti(client):
    first = approved(client, "h7")
    second = post(client, clean("h7")).json()
    assert second["decision"] == "approve" and second["clearance"]
    assert second["clearance"] != first["clearance"]


def test_no_clearance_reissue_after_terminal_report(client):
    req = make_request("h8", "Eggs", "groceries", 6, qty=2, perishable=True,
                       mandate=make_mandate("m-h8", total_budget=10,
                                            allowed_categories=["groceries"]))
    first = post(client, req).json()
    assert first["decision"] == "approve" and first["clearance"]
    report(client, request_id="h8", outcome="failed", reason_code="BANK_DECLINED")
    assert db.mandate_spent("m-h8") == 0            # reservation released
    retry = post(client, req).json()
    assert retry["decision"] == "approve"           # stored decision is returned...
    assert retry["clearance"] is None               # ...but no fresh clearance to pay with
    assert "clearance_not_reissued_after_report" in retry["directives"]


def test_no_clearance_reissue_after_paid(client):
    approved(client, "h9")
    report(client, request_id="h9", outcome="paid", payment_source="upi:a@bank")
    retry = post(client, clean("h9")).json()
    assert retry["clearance"] is None


def test_no_clearance_reissue_after_mandate_expiry(client, monkeypatch):
    import harness.main as main

    approved(client, "h10")
    # Pretend the wall clock has moved past the mandate's expiry.
    monkeypatch.setattr(main, "_mandate_expired", lambda req: True)
    retry = post(client, clean("h10")).json()
    assert retry["decision"] == "approve" and retry["clearance"] is None
    assert "clearance_not_reissued_mandate_expired" in retry["directives"]


# ---- enum / field validation

def test_case_variants_of_rail_and_payment_kind_cannot_bypass_checks(client):
    r = post(client, clean("h11", rail="CARD", auth_factors=["atm_pin"])).json()
    assert r["decision"] == "block"
    r = post(client, clean("h12", payment_kind="Recurring")).json()
    assert r["decision"] == "block"
    ok = clean("h13", payment_kind="RECURRING", umn="UMN123",
               pre_debit_notice_hours=24)
    assert post(client, ok).json()["decision"] == "approve"


def test_unknown_rail_or_payment_kind_is_rejected():
    with pytest.raises(ValidationError):
        clean("h14", rail="carrier_pigeon")
    with pytest.raises(ValidationError):
        clean("h15", payment_kind="subscription")


def test_unknown_fields_are_rejected_not_dropped(client):
    body = clean("h16").model_dump(mode="json")
    body["cross_boder"] = True                       # typo'd compliance flag
    assert client.post("/evaluate", json=body).status_code == 422
    body = clean("h16").model_dump(mode="json")
    body["mandate"]["total_budjet"] = 5
    assert client.post("/evaluate", json=body).status_code == 422


def test_request_user_must_match_mandate_user(client):
    with pytest.raises(ValidationError):
        make_request("h17", "ThinkPad T14", "electronics", 850, user_id="someone-else")


# ---- card scrubbing everywhere

@pytest.mark.parametrize("text", [
    "4111.1111.1111.1111",
    "4111/1111/1111/1111",
    "4111\u200b1111\u200b1111\u200b1111",
    "4111_1111_1111_1111",
    "cvv123",
    "cvv is 1 2 3",
    "cvc: 1234",
])
def test_scrub_variants(text):
    out, found = scrub_text(f"pay with {text} please")
    assert found and "4111" not in out and "123" not in out


def test_scrub_leaves_ordinary_numbers_alone():
    out, found = scrub_text("order 1234567890123, total 850, qty 4")
    assert not found and "1234567890123" in out


def test_intake_text_is_scrubbed_before_storage_and_llm(client, monkeypatch):
    seen = []
    monkeypatch.setattr(intake, "extract",
                        lambda text: seen.append(text) or json.dumps(
                            {"items": [], "total_budget": None}))
    r = client.post("/intake", json={
        "user_id": "u1",
        "text": "Buy 2 milk at most 3 each, budget 6, card 4111.1111.1111.1111 cvv123",
    }).json()
    assert seen and "4111" not in seen[0]           # LLM never sees the PAN
    row = db.get_intake(r["intake_id"])
    assert "4111" not in row["text"] and "cvv123" not in row["text"]


def test_report_fields_are_scrubbed_before_storage(client):
    approved(client, "h18")
    assert report(client, request_id="h18", outcome="paid",
                  payment_source="card 4111/1111/1111/1111").status_code == 200
    assert "4111" not in db.get_payment_source("h18")


# ---- LLM daily cap

def test_llm_match_respects_daily_cap(client, monkeypatch):
    monkeypatch.setenv("HARNESS_LLM_ENABLED", "1")
    monkeypatch.setenv("HARNESS_LLM_MAX_CALLS_PER_DAY", "0")
    calls = []
    monkeypatch.setattr(llm_match, "ask",
                        lambda q, i: calls.append(1) or '{"match_score": 0.9, "reason": "ok"}')
    sig = llm_match.check_item_match(clean("h19"))
    assert sig.name == "item_match_unverified" and not calls


def test_llm_calls_are_recorded_against_the_cap(client, monkeypatch):
    monkeypatch.setenv("HARNESS_LLM_ENABLED", "1")
    monkeypatch.setenv("HARNESS_LLM_MAX_CALLS_PER_DAY", "1")
    monkeypatch.setattr(llm_match, "ask",
                        lambda q, i: '{"match_score": 0.9, "reason": "ok"}')
    assert llm_match.check_item_match(clean("h20")).name == "item_mismatch"
    # Second, uncached item: cap reached, so no call and an unverified signal.
    other = make_request("h21", "Gaming console", "electronics", 500)
    assert llm_match.check_item_match(other).name == "item_match_unverified"


def test_intake_respects_daily_cap(client, monkeypatch):
    monkeypatch.setenv("HARNESS_LLM_MAX_CALLS_PER_DAY", "0")
    calls = []
    monkeypatch.setattr(intake, "extract", lambda text: calls.append(text) or "{}")
    r = client.post("/intake", json={
        "user_id": "u1",
        "text": "Buy 4 body wash at most 5 each, total budget 20",
    }).json()
    assert r["status"] == "needs_clarification" and not calls
