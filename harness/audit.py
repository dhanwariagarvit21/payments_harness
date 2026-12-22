import base64
import hashlib
import hmac
import json
import os
import time
import uuid
import warnings
from datetime import datetime

from harness import db
from harness.config import is_dev_env

GENESIS = "0" * 64
CLEARANCE_SECONDS = 600
_DEV_KEY = "dev-only-key-change-me"
_dev_key_warned = False


def assert_india_region() -> None:
    """A deployment guard, not proof: set HARNESS_DATA_REGION=IN only on
    India-hosted infrastructure. Unset fails closed outside dev/test —
    silently assuming "IN" would make the guard meaningless."""
    region = os.environ.get("HARNESS_DATA_REGION")
    if region == "IN":
        return
    if region is None and is_dev_env():
        warnings.warn("HARNESS_DATA_REGION is not set; allowed only because "
                      "HARNESS_ENV is a dev/test environment.", stacklevel=2)
        return
    raise RuntimeError(
        "Audit data must stay on India-hosted infrastructure: set "
        "HARNESS_DATA_REGION=IN (or HARNESS_ENV=development for a local demo).")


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
    # A shared secret. In production use public-key signatures so a PA can
    # verify but never forge. The known dev key is only usable when
    # HARNESS_ENV explicitly says dev/test; otherwise anyone who read this
    # repo could forge clearances against a deployment that forgot the env var.
    key = os.environ.get("HARNESS_SIGNING_KEY")
    if key:
        return key.encode()
    if is_dev_env():
        global _dev_key_warned
        if not _dev_key_warned:
            _dev_key_warned = True
            warnings.warn("HARNESS_SIGNING_KEY is not set; using the known dev key. "
                          "Never do this outside a local demo.", stacklevel=2)
        return _DEV_KEY.encode()
    raise RuntimeError(
        "HARNESS_SIGNING_KEY must be set (or HARNESS_ENV=development for a local demo).")


def assert_signing_configured() -> None:
    """Fail at startup, not on the first approved purchase."""
    _key()


def issue_clearance(req) -> str:
    claims = {"rid": req.request_id, "mid": req.payee.merchant_id, "amt": req.price,
              "mandate": req.mandate.mandate_id, "pa": req.payee.pa_id,
              "uid": req.user_id, "jti": uuid.uuid4().hex,
              "iat": int(time.time()), "exp": int(time.time()) + CLEARANCE_SECONDS}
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
