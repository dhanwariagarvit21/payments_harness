import base64
import hashlib
import hmac
import json
import os
import time
from datetime import datetime

from harness import db

GENESIS = "0" * 64
CLEARANCE_SECONDS = 600


def assert_india_region() -> None:
    """A deployment guard, not proof: set HARNESS_DATA_REGION=IN only on India-hosted infrastructure."""
    if os.environ.get("HARNESS_DATA_REGION", "IN") != "IN":
        raise RuntimeError("Audit data must stay on India-hosted infrastructure (HARNESS_DATA_REGION=IN).")


def append(req, result) -> str:
    entry = {
        "ts": datetime.now().isoformat(),
        "request_id": req.request_id,
        "mandate_id": req.mandate.mandate_id,
        "user_id": req.user_id,
        "amount": req.price,
        "merchant_id": req.payee.merchant_id,
        "pa_id": req.payee.pa_id,
        "decision": result.decision.value,
        "reason": result.reason,
        "signals": [{"name": s.name, "triggered": s.triggered, "weight": s.weight,
                     "blocking": s.blocking, "citation": s.citation} for s in result.signals],
    }
    payload = json.dumps(entry, sort_keys=True)
    conn = db._connect()
    row = conn.execute("SELECT hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
    prev = row["hash"] if row else GENESIS
    digest = hashlib.sha256((prev + payload).encode()).hexdigest()
    conn.execute("INSERT INTO audit_log (ts, request_id, decision, payload_json, prev_hash, hash) "
                 "VALUES (?, ?, ?, ?, ?, ?)",
                 (entry["ts"], req.request_id, entry["decision"], payload, prev, digest))
    conn.commit()
    conn.close()
    return digest


def verify_chain() -> tuple[bool, int | None]:
    conn = db._connect()
    prev = GENESIS
    for row in conn.execute("SELECT * FROM audit_log ORDER BY id").fetchall():
        expected = hashlib.sha256((prev + row["payload_json"]).encode()).hexdigest()
        if row["prev_hash"] != prev or row["hash"] != expected:
            conn.close()
            return False, row["id"]
        prev = row["hash"]
    conn.close()
    return True, None


def _key() -> bytes:
    # Demo only: a shared secret. In production use public-key signatures so a PA can verify but never forge.
    return os.environ.get("HARNESS_SIGNING_KEY", "dev-only-key-change-me").encode()


def issue_clearance(req) -> str:
    claims = {"rid": req.request_id, "mid": req.payee.merchant_id, "amt": req.price,
              "mandate": req.mandate.mandate_id, "exp": int(time.time()) + CLEARANCE_SECONDS}
    body = base64.urlsafe_b64encode(json.dumps(claims, sort_keys=True).encode()).decode()
    return f"{body}.{hmac.new(_key(), body.encode(), hashlib.sha256).hexdigest()}"


def verify_clearance(token: str) -> dict:
    try:
        body, sig = token.rsplit(".", 1)
    except (ValueError, AttributeError):
        raise ValueError("malformed clearance")
    if not hmac.compare_digest(sig, hmac.new(_key(), body.encode(), hashlib.sha256).hexdigest()):
        raise ValueError("bad clearance signature")
    claims = json.loads(base64.urlsafe_b64decode(body.encode()))
    if claims["exp"] < time.time():
        raise ValueError("clearance expired")
    return claims