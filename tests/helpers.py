from datetime import datetime

from harness.schemas import Mandate, Payee, PurchaseRequest


def make_mandate(mandate_id, **overrides):
    base = dict(
        user_id="u1", mandate_id=mandate_id, max_per_purchase=1000, total_budget=2000,
        allowed_categories=["electronics", "toiletries", "groceries"],
        expires_at=datetime(2026, 12, 31),
    )
    base.update(overrides)
    return Mandate(**base)


def make_request(rid, item, category, price, qty=1, perishable=False, mandate=None,
                 query="a laptop for coding", **extra):
    fields = dict(
        request_id=rid, user_id="u1", user_query=query, item=item, category=category,
        merchant="shop.example", price=price, quantity=qty, perishable=perishable,
        timestamp=datetime(2026, 11, 26),
        mandate=mandate or make_mandate(f"m-{rid}"),
        payee=Payee(merchant_id="m-1", mcc="5411", pa_id="pa-test", routing="escrow"),
    )
    fields.update(extra)
    return PurchaseRequest(**fields)