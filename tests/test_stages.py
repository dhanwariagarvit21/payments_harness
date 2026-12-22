import re
from pathlib import Path

import pytest

from harness import audit, db
from harness.schemas import Payee
from tests.helpers import make_mandate, make_request


def post(client, req):
    return client.post("/evaluate", json=req.model_dump(mode="json"))


def decision(client, req):
    return post(client, req).json()["decision"]


def payee(**kw):
    base = dict(merchant_id="m-1", mcc="5411", pa_id="pa-test", routing="escrow")
    base.update(kw)
    return Payee(**base)


def clean(rid, **extra):
    return make_request(rid, "ThinkPad T14", "electronics", 850, **extra)


def test_clean_request_is_approved(client):
    assert decision(client, clean("s0")) == "approve"


def test_unauthorised_payment_aggregator_is_blocked(client):
    assert decision(client, clean("s1", payee=payee(pa_id="pa-unknown"))) == "block"


def test_a_block_beats_a_reauth(client):
    r = make_request("s1b", "MacBook Pro", "electronics", 1400, payee=payee(pa_id="pa-unknown"))
    assert decision(client, r) == "block"


def test_missing_merchant_category_code_is_blocked(client):
    assert decision(client, clean("s2", payee=payee(mcc=""))) == "block"


def test_unverified_fund_routing_is_blocked(client):
    assert decision(client, clean("s3", payee=payee(routing="pooled_wallet"))) == "block"


def test_marketplace_seller_must_be_onboarded(client):
    assert decision(client, clean("s4", payee=payee(is_marketplace=True, seller_onboarded=False))) == "block"
    assert decision(client, clean("s4b", payee=payee(is_marketplace=True, seller_onboarded=True))) == "approve"


def test_atm_pin_is_blocked_for_card_not_present(client):
    assert decision(client, clean("s5", rail="card", auth_factors=["atm_pin"])) == "block"
    assert decision(client, clean("s5b", rail="card", auth_factors=["otp"])) == "approve"


def test_recurring_payment_needs_a_mandate_reference_and_notice(client):
    assert decision(client, clean("s6", payment_kind="recurring")) == "block"
    ok = clean("s6b", payment_kind="recurring", umn="UMN123", pre_debit_notice_hours=24)
    assert decision(client, ok) == "approve"


def test_cross_border_rules(client):
    big = make_mandate("m-cb", max_per_purchase=5_000_000, total_budget=5_000_000)
    meta = dict(cross_border=True, cross_border_purpose="P0802", invoice_ref="INV-1")
    over = make_request("s7", "ThinkPad T14", "electronics", 2_600_000, mandate=big, **meta)
    assert decision(client, over) == "block"
    assert decision(client, clean("s7b", cross_border=True, small_ppi=True,
                                  cross_border_purpose="P0802", invoice_ref="INV-1")) == "block"
    assert decision(client, clean("s7c", cross_border=True)) == "block"
    assert decision(client, clean("s7d", **meta)) == "approve"


def test_fee_lines_must_add_up_to_the_amount(client):
    bad = clean("s8", charges=[{"label": "item", "amount": 800}, {"label": "delivery", "amount": 30}])
    good = clean("s8b", charges=[{"label": "item", "amount": 800}, {"label": "delivery", "amount": 50}])
    assert decision(client, bad) == "reauth"
    assert decision(client, good) == "approve"


def test_card_numbers_are_blocked_and_never_stored(client):
    r = clean("s9", query="my card is 4111 1111 1111 1111 cvv 123")
    assert post(client, r).json()["decision"] == "block"
    conn = db._connect()
    dump = " ".join(str(v) for t in ("responses", "audit_log", "attempts")
                    for row in conn.execute(f"SELECT * FROM {t}") for v in tuple(row))
    conn.close()
    assert "4111" not in dump and "cvv 123" not in dump.lower()


def test_approval_carries_a_valid_clearance_and_directives(client):
    res = post(client, clean("s10")).json()
    claims = audit.verify_clearance(res["clearance"])
    assert claims["rid"] == "s10" and claims["amt"] == 850
    assert "pay_only_via:pa-test" in res["directives"]
    last = res["clearance"][-1]
    with pytest.raises(ValueError):
        audit.verify_clearance(res["clearance"][:-1] + ("0" if last != "0" else "1"))


def test_non_approvals_carry_no_clearance(client):
    res = post(client, make_request("s11", "MacBook Pro", "electronics", 1400)).json()
    assert res["decision"] == "reauth" and res["clearance"] is None


def test_audit_chain_detects_tampering(client):
    post(client, clean("s12"))
    post(client, make_request("s12b", "MacBook Pro", "electronics", 1400))
    assert audit.verify_chain() == (True, None)
    conn = db._connect()
    conn.execute("UPDATE audit_log SET payload_json = payload_json || ' ' WHERE id = 1")
    conn.commit()
    conn.close()
    ok, broken = audit.verify_chain()
    assert not ok and broken == 1


def report(client, **body):
    return client.post("/report", json=body)


def test_failed_payment_releases_the_budget(client):
    m = make_mandate("m-fail", total_budget=10, allowed_categories=["groceries"])
    a = make_request("s13a", "Eggs", "groceries", 6, qty=2, perishable=True, mandate=m)
    assert decision(client, a) == "approve" and db.mandate_spent("m-fail") == 6
    assert report(client, request_id="s13a", outcome="failed", reason_code="BANK_DECLINED").status_code == 200
    assert db.mandate_spent("m-fail") == 0
    b = make_request("s13b", "Bread", "groceries", 6, qty=2, perishable=True, mandate=m)
    assert decision(client, b) == "approve"


def test_refunds_must_return_to_the_original_source(client):
    assert decision(client, clean("s14")) == "approve"
    assert report(client, request_id="s14", outcome="paid", payment_source="upi:a@bank").status_code == 200
    assert report(client, request_id="s14", outcome="refunded", refund_to="upi:other@bank").status_code == 409
    assert report(client, request_id="s14", outcome="refunded", refund_to="upi:a@bank").status_code == 200
    # Intentional behaviour change: "refunded" is terminal, so a second refund
    # report is rejected even with payer_opted_alternate set.
    assert report(client, request_id="s14", outcome="refunded", refund_to="upi:other@bank",
                  payer_opted_alternate=True).status_code == 409


def test_only_approved_requests_can_be_reported(client):
    post(client, make_request("s15", "MacBook Pro", "electronics", 1400))
    assert report(client, request_id="s15", outcome="paid", payment_source="upi:a@bank").status_code == 409


def test_debited_failures_without_a_refund_become_overdue(client):
    decision(client, clean("s16"))
    report(client, request_id="s16", outcome="failed", reason_code="TIMEOUT", money_debited=True)
    assert [r["request_id"] for r in db.overdue_failures("9999-12-31T00:00:00")] == ["s16"]


def test_harness_package_never_touches_money():
    for f in Path("harness").glob("*.py"):
        src = f.read_text()
        assert "mock_bank" not in src, f.name
        assert not re.search(r"\bcharge\(", src), f.name