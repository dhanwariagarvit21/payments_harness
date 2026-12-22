from datetime import datetime

import httpx
from rich.console import Console
from rich.markup import escape
from mock_bank.bank import charge as pa_charge
from harness.schemas import Mandate,Payee,PurchaseRequest

console = Console()
URL = "http://127.0.0.1:8000/evaluate"
REPORT_URL = "http://127.0.0.1:8000/report"
PAYEE = Payee(merchant_id="m-demo", mcc="5411", pa_id="pa-demo", routing="escrow")

def make_request(rid, item, category, price, qty=1, perishable=False,
                 query="a laptop for coding", m=None):
    used = m or mandate.model_copy(update={"mandate_id": f"m-{rid}"})
    return PurchaseRequest(
        request_id=rid, user_id="u1", user_query=query, item=item,
        category=category, merchant="shop.example", price=price,
        quantity=qty, perishable=perishable, payee=PAYEE,
        timestamp=datetime(2026, 11, 26), mandate=used,
    )

mandate = Mandate(
    user_id="u1",
    max_per_purchase=1000,
    total_budget=2000,
    allowed_categories=["electronics", "toiletries", "groceries"],
    expires_at=datetime(2026, 12, 31),
)


expired_mandate = Mandate(
    user_id="u1", max_per_purchase=1000, total_budget=2000,
    allowed_categories=["electronics"], expires_at=datetime(2026, 11, 1),
)
budget_mandate = Mandate(
    user_id="u1", mandate_id="mB", max_per_purchase=1000, total_budget=10,
    allowed_categories=["groceries"], expires_at=datetime(2026, 12, 31),
)
attempts_mandate = mandate.model_copy(update={"mandate_id": "mA"})

# (request, expected decision)
SCENARIOS = [
    (make_request("r1", "ThinkPad X1", "electronics", 900), "approve"),
    (make_request("r2", "MacBook Pro", "electronics", 1400), "reauth"),
    (make_request("r3", "Running shoes", "footwear", 80), "reauth"),
    (make_request("r4", "ThinkPad X1", "electronics", 900, m=expired_mandate), "reauth"),
    (make_request("r5", "Body wash", "toiletries", 20, qty=4), "approve"),
    (make_request("r6", "Body wash", "toiletries", 40, qty=8), "reauth"),  
    (make_request("r7", "Body wash", "toiletries", 5, qty=1), "reauth"),   
    (make_request("r8", "Body wash", "toiletries", 20, qty=4), "reauth"),
    (make_request("r9", "Milk", "groceries", 6, qty=2, perishable=True), "approve"),
    (make_request("r10", "Milk", "groceries", 6, qty=2, perishable=True, m=budget_mandate), "approve"),
    (make_request("r11", "Milk", "groceries", 6, qty=2, perishable=True, m=budget_mandate), "reauth"),
    (make_request("r12", "MacBook Pro", "electronics", 1400, m=attempts_mandate), "reauth"),
    (make_request("r13", "MacBook Pro", "electronics", 1400, m=attempts_mandate), "reauth"),
    (make_request("r14", "MacBook Pro", "electronics", 1400, m=attempts_mandate), "reauth"),
    (make_request("r15", "MacBook Pro", "electronics", 1400, m=attempts_mandate), "block"),
]

def main():
    # trust_env=False: the harness is on localhost, proxy env vars must not apply
    with httpx.Client(trust_env=False, timeout=10) as client:
        for req, expected in SCENARIOS:
            resp = client.post(URL, json=req.model_dump(mode="json")).json()
            got = resp["decision"]
            if got == "approve":    # the agent, not the harness, pays through the licensed PA
                pa_charge(resp["clearance"], req.price, req.payee.merchant_id, req.request_id)
                client.post(REPORT_URL, json={"request_id": req.request_id, "outcome": "paid",
                                              "payment_source": "upi:demo@bank"})
            ok = got == expected
            tag = "[green]PASS[/green]" if ok else "[red]FAIL[/red]"
            extra = "" if ok else f" -> {escape(resp['reason'])}"
            console.print(f"{tag} {req.request_id} {req.item}: expected {expected}, got {got}{extra}")

if __name__ == "__main__":
    main()