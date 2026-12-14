import re

from harness.schemas import PurchaseRequest

PAN_RE = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
CVV_RE = re.compile(r"\b(?:cvv2?|cvc)\b\D{0,5}\d{3,4}\b", re.I)


def _luhn_ok(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        alt = not alt
    return total % 10 == 0


def scrub_text(text: str) -> tuple[str, bool]:
    found = False

    def repl(m):
        nonlocal found
        digits = re.sub(r"\D", "", m.group())
        if 13 <= len(digits) <= 19 and _luhn_ok(digits):
            found = True
            return "[CARD-REDACTED]"
        return m.group()

    out = PAN_RE.sub(repl, text)
    if CVV_RE.search(out):
        found = True
        out = CVV_RE.sub("[CVV-REDACTED]", out)
    return out, found


def _walk(obj):
    if isinstance(obj, str):
        return scrub_text(obj)
    if isinstance(obj, dict):
        items = {k: _walk(v) for k, v in obj.items()}
        return {k: v[0] for k, v in items.items()}, any(v[1] for v in items.values())
    if isinstance(obj, list):
        items = [_walk(v) for v in obj]
        return [v[0] for v in items], any(v[1] for v in items)
    return obj, False


def sanitize_request(req: PurchaseRequest) -> tuple[PurchaseRequest, bool]:
    """Remove card numbers and CVVs from every text field before anything is stored, logged, or sent to an LLM."""
    cleaned, found = _walk(req.model_dump())
    return PurchaseRequest.model_validate(cleaned), found