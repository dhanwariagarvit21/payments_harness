import threading
import harness.main as main
from harness import db
from tests.helpers import make_mandate, make_request


def post(client, req):
    return client.post("/evaluate", json=req.model_dump(mode="json"))


def run_threads(fns):
    barrier = threading.Barrier(len(fns))

    def wrap(fn):
        def inner():
            barrier.wait()
            fn()
        return inner

    threads = [threading.Thread(target=wrap(fn)) for fn in fns]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


def test_duplicate_request_returns_the_same_decision_and_authorises_once(client):
    req = make_request("id1", "Eggs", "groceries", 6, qty=2, perishable=True)
    first = post(client, req).json()
    second = post(client, req).json()
    assert first["decision"] == second["decision"] == "approve"
    assert db.ledger_count("id1") == 1


def test_retried_reauth_counts_as_one_attempt(client):
    req = make_request("id2", "MacBook Pro", "electronics", 1400)
    decisions = [post(client, req).json()["decision"] for _ in range(5)]
    assert decisions == ["reauth"] * 5
    assert db.failed_attempts(req.mandate.mandate_id) == 1


def test_same_id_with_a_different_request_is_rejected(client):
    first = make_request("id3", "Eggs", "groceries", 6, qty=2, perishable=True)
    other = make_request("id3", "Eggs", "groceries", 60, qty=2, perishable=True)
    assert post(client, first).status_code == 200
    assert post(client, other).status_code == 409


def test_ten_simultaneous_duplicates_authorise_once(client):
    req = make_request("id4", "Eggs", "groceries", 6, qty=2, perishable=True)
    run_threads([lambda: main.evaluate(req)] * 10)
    assert db.ledger_count("id4") == 1


def test_racing_requests_cannot_overspend_a_budget(client):
    for i in range(10):
        m = make_mandate(f"race{i}", total_budget=10, allowed_categories=["groceries"])
        a = make_request(f"ra{i}", "Eggs", "groceries", 6, qty=2, perishable=True, mandate=m)
        b = make_request(f"rb{i}", "Bread", "groceries", 6, qty=2, perishable=True, mandate=m)
        run_threads([lambda: main.evaluate(a), lambda: main.evaluate(b)])
        assert db.mandate_spent(f"race{i}") <= 10