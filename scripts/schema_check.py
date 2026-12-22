"""Sanity-check the request schema: a valid request parses, an invalid one
(negative price) is rejected before it can reach any decision logic."""
from datetime import datetime

from pydantic import ValidationError

from harness.schemas import Mandate, Payee, PurchaseRequest

mandate = Mandate(
    user_id="u1", max_per_purchase=1000, total_budget=2000,
    allowed_categories=["electronics"], expires_at=datetime(2027, 12, 1),
)
req = PurchaseRequest(
    request_id="r1", user_id="u1", user_query="a laptop for coding",
    item="ThinkPad X1", category="electronics", merchant="shop.example",
    price=900, timestamp=datetime(2026, 11, 26), mandate=mandate,
    payee=Payee(merchant_id="m-1", mcc="5411", pa_id="pa-test", routing="escrow"),
)
print("valid request parsed:")
print(req.model_dump_json(indent=2))

try:
    PurchaseRequest(**{**req.model_dump(), "price": -5})
    print("ERROR: negative price was accepted")
except ValidationError as e:
    print(f"negative price correctly rejected: {e.errors()[0]['msg']}")
