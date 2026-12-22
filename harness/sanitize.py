import re

from harness.schemas import PurchaseRequest

# Card numbers arrive in many shapes: "4111 1111 ...", "4111-1111-...",
# "4111.1111...", "4111/1111/...", even zero-width-space separated. Accept
# any of those separators between digits; the Luhn check below keeps
# ordinary long numbers (order ids, amounts) from being redacted.
_SEPARATORS = " \t\\-./_\\u200b\\u200c\\ufeff"
PAN_RE = re.compile(rf"(?<!\d)(?:\d[{_SEPARATORS}]?){{13,19}}(?!\d)")
# "cvv 123", "cvv123", "cvc: 1234", "cvv is 1 2 3" all count.
CVV_RE = re.compile(
    r"\b(?:cvv2?|cvc)(?:\s*(?:is|:|=|-)\s*|\s*)?(?:\d[ -]?){2,3}\d\b", re.I)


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
    """Redact Luhn-valid card numbers and labelled CVVs from free text."""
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
        # Keys are scrubbed too: a card number used as a dict key is still
        # card data once the payload is stored or logged.
        cleaned, found = {}, False
        for k, v in obj.items():
            new_key, key_found = scrub_text(k) if isinstance(k, str) else (k, False)
            new_value, value_found = _walk(v)
            cleaned[new_key] = new_value
            found = found or key_found or value_found
        return cleaned, found
    if isinstance(obj, list):
        items = [_walk(v) for v in obj]
        return [v[0] for v in items], any(v[1] for v in items)
    return obj, False


def sanitize_request(req: PurchaseRequest) -> tuple[PurchaseRequest, bool]:
    """Remove card numbers and CVVs from every text field before anything is stored, logged, or sent to an LLM."""
    cleaned, found = _walk(req.model_dump())
    return PurchaseRequest.model_validate(cleaned), found
