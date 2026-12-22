from harness import audit

_paid: dict[str, dict] = {}


def charge(clearance: str, amount: float, merchant_id: str, request_id: str) -> dict:
    claims = audit.verify_clearance(clearance)           # raises ValueError if forged, expired, or malformed
    if claims.get("su"):
        print(f"[PA] step-up '{claims['su']}' requested from the user (simulated: approved)")
    if (claims["rid"], claims["amt"], claims["mid"]) != (request_id, amount, merchant_id):
        raise ValueError("clearance does not match this payment")
    if request_id in _paid:                              # PA-side idempotency
        return _paid[request_id]
    _paid[request_id] = {"status": "paid", "request_id": request_id, "amount": amount}
    print(f"[PA] paid {amount:.2f} to {merchant_id} for {request_id}")
    return _paid[request_id]