from harness import db
from tests.helpers import make_request


def fill_pool(item, buyers, total=100):
    rows = [(f"p{i}", item if i < buyers else "Other", "x", 1, 0, 5.0, "2026-06-01")
            for i in range(total)]
    db.insert_pool_many(rows)


def post(client, req):
    return client.post("/evaluate", json=req.model_dump(mode="json")).json()


def test_rare_and_new_item_asks_reauth(client):
    fill_pool("Gaming console", buyers=0)
    r = post(client, make_request("t20", "Gaming console", "electronics", 500))
    assert r["decision"] == "reauth"
    assert any(s["name"] == "rare_item" and s["triggered"] for s in r["signals"])


def test_common_item_is_not_rare(client):
    fill_pool("ThinkPad X1", buyers=50)
    r = post(client, make_request("t21", "ThinkPad X1", "electronics", 900))
    assert r["decision"] == "approve"
    assert not any(s["name"] == "rare_item" and s["triggered"] for s in r["signals"])


def test_small_pool_is_ignored(client):
    fill_pool("Gaming console", buyers=0, total=10)
    r = post(client, make_request("t22", "Gaming console", "electronics", 500))
    assert r["decision"] == "approve"