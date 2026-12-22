from harness import audit, db
from tests.helpers import make_mandate, make_request


def post(client, req):
    return client.post("/evaluate", json=req.model_dump(mode="json"))


def test_unpaid_approvals_expire_and_release_budget_and_history(client):
    m = make_mandate("m-exp", total_budget=10, allowed_categories=["groceries"])
    a = make_request("e1", "Eggs", "groceries", 6, qty=2, perishable=True, mandate=m)
    assert post(client, a).json()["decision"] == "approve" and db.mandate_spent("m-exp") == 6
    conn = db._connect()
    conn.execute("UPDATE ledger SET created = '2000-01-01T00:00:00' WHERE request_id = 'e1'")
    conn.commit()
    conn.close()
    b = make_request("e2", "Bread", "groceries", 6, qty=2, perishable=True, mandate=m)
    assert post(client, b).json()["decision"] == "approve"      # the stale reservation was released first
    assert db.mandate_spent("m-exp") == 6


def test_an_expired_approval_cannot_be_replayed(client):
    req = make_request("e3", "Eggs", "groceries", 6, qty=2, perishable=True)
    assert post(client, req).json()["decision"] == "approve"
    conn = db._connect()
    conn.execute("UPDATE ledger SET status = 'released' WHERE request_id = 'e3'")
    conn.commit()
    conn.close()
    assert post(client, req).status_code == 409


def test_step_up_is_enforced_by_the_pa_not_asked_of_the_agent(client):
    res = post(client, make_request("e4", "Eggs", "groceries", 6, qty=2, perishable=True)).json()
    assert not any(d.startswith("step_up") for d in res["directives"])
    assert audit.verify_clearance(res["clearance"])["su"] == "device_auth"