import os
import sqlite3
from datetime import datetime

from harness.config import is_dev_env

DB_PATH = os.environ.get("HARNESS_DB_PATH", "harness.db")


def _connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(reset: bool = False):
    conn = _connect()
    if reset:
        for table in ("purchases", "ledger", "attempts", "responses",
                      "payments", "events", "audit_log", "authorised_pas",
                      "pooled_purchases", "llm_cache", "llm_usage",
                      "intakes", "mandates"):
            conn.execute(f"DROP TABLE IF EXISTS {table}")
    for statement in (
        """CREATE TABLE IF NOT EXISTS purchases (
            id INTEGER PRIMARY KEY, user_id TEXT, item TEXT, category TEXT,
            quantity INTEGER, perishable INTEGER, price REAL, ts TEXT, request_id TEXT)""",
        """CREATE TABLE IF NOT EXISTS ledger (
            id INTEGER PRIMARY KEY, mandate_id TEXT, request_id TEXT, amount REAL,
            status TEXT DEFAULT 'reserved')""",
        """CREATE TABLE IF NOT EXISTS attempts (
            id INTEGER PRIMARY KEY, mandate_id TEXT, request_id TEXT, decision TEXT)""",
        """CREATE TABLE IF NOT EXISTS pooled_purchases (
            id INTEGER PRIMARY KEY, user_id TEXT, item TEXT, category TEXT,
            quantity INTEGER, perishable INTEGER, price REAL, ts TEXT)""",
        """CREATE TABLE IF NOT EXISTS llm_cache (
            query TEXT, item TEXT, score REAL, reason TEXT, PRIMARY KEY (query, item))""",
        """CREATE TABLE IF NOT EXISTS llm_usage (
            id INTEGER PRIMARY KEY, day TEXT, model TEXT, input_tokens INTEGER, output_tokens INTEGER)""",
        """CREATE TABLE IF NOT EXISTS intakes (
            id TEXT PRIMARY KEY, user_id TEXT, text TEXT, status TEXT, draft_json TEXT)""",
        """CREATE TABLE IF NOT EXISTS mandates (
            mandate_id TEXT PRIMARY KEY, user_id TEXT, mandate_json TEXT, status TEXT)""",
        """CREATE TABLE IF NOT EXISTS responses (
            request_id TEXT PRIMARY KEY, fingerprint TEXT, response_json TEXT)""",
        """CREATE TABLE IF NOT EXISTS authorised_pas (pa_id TEXT PRIMARY KEY)""",
        """CREATE TABLE IF NOT EXISTS payments (
            request_id TEXT PRIMARY KEY, source TEXT, status TEXT)""",
        """CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY, request_id TEXT, ts TEXT, kind TEXT,
            reason_code TEXT, detail TEXT, tat_deadline TEXT)""",
        """CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY, ts TEXT, request_id TEXT, decision TEXT,
            payload_json TEXT, prev_hash TEXT, hash TEXT)""",
    ):
        conn.execute(statement)
    # Demo aggregators are seeded only in dev/test (or on explicit opt-in):
    # a production database must never treat "pa-demo" as authorised.
    if is_dev_env() or os.environ.get("HARNESS_SEED_DEMO_PAS") == "1":
        conn.execute("INSERT OR IGNORE INTO authorised_pas (pa_id) VALUES ('pa-test')")
        conn.execute("INSERT OR IGNORE INTO authorised_pas (pa_id) VALUES ('pa-demo')")
    conn.commit()
    conn.close()


# ---- user history
def insert_purchase(user_id, item, category, quantity, perishable, price, ts, request_id=None):
    conn = _connect()
    conn.execute(
        "INSERT INTO purchases (user_id, item, category, quantity, perishable, price, ts, request_id) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (user_id, item, category, quantity, int(perishable), price, ts, request_id))
    conn.commit()
    conn.close()


def record_purchase(req):
    insert_purchase(req.user_id, req.item, req.category, req.quantity, req.perishable,
                    req.price, req.timestamp.date().isoformat(), req.request_id)


def delete_purchase(request_id):
    conn = _connect()
    conn.execute("DELETE FROM purchases WHERE request_id = ?", (request_id,))
    conn.commit()
    conn.close()


def category_rows(user_id, category):
    conn = _connect()
    rows = conn.execute("SELECT * FROM purchases WHERE user_id = ? AND category = ?",
                        (user_id, category)).fetchall()
    conn.close()
    return rows


# ---- budget reservations (the harness holds no funds; this is a promise-to-spend counter)
def record_spend(mandate_id, request_id, amount):
    conn = _connect()
    conn.execute("INSERT INTO ledger (mandate_id, request_id, amount, status) VALUES (?, ?, ?, 'reserved')",
                 (mandate_id, request_id, amount))
    conn.commit()
    conn.close()


def _set_ledger_status(request_id, status):
    conn = _connect()
    conn.execute("UPDATE ledger SET status = ? WHERE request_id = ?", (status, request_id))
    conn.commit()
    conn.close()


def confirm_spend(request_id):
    _set_ledger_status(request_id, "paid")


def release_spend(request_id):
    _set_ledger_status(request_id, "released")


def mandate_spent(mandate_id):
    conn = _connect()
    total = conn.execute("SELECT COALESCE(SUM(amount), 0) FROM ledger "
                         "WHERE mandate_id = ? AND status != 'released'", (mandate_id,)).fetchone()[0]
    conn.close()
    return total


def ledger_count(request_id):
    conn = _connect()
    n = conn.execute("SELECT COUNT(*) FROM ledger WHERE request_id = ?", (request_id,)).fetchone()[0]
    conn.close()
    return n


# ---- attempts
def record_attempt(mandate_id, request_id, decision):
    conn = _connect()
    conn.execute("INSERT INTO attempts (mandate_id, request_id, decision) VALUES (?, ?, ?)",
                 (mandate_id, request_id, decision))
    conn.commit()
    conn.close()


def failed_attempts(mandate_id):
    conn = _connect()
    n = conn.execute("SELECT COUNT(*) FROM attempts WHERE mandate_id = ? AND decision != 'approve'",
                     (mandate_id,)).fetchone()[0]
    conn.close()
    return n


# ---- pooled users
def clear_pool():
    conn = _connect()
    conn.execute("DELETE FROM pooled_purchases")
    conn.commit()
    conn.close()


def insert_pool_many(rows):
    conn = _connect()
    conn.executemany("INSERT INTO pooled_purchases (user_id, item, category, quantity, perishable, price, ts) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    conn.commit()
    conn.close()


def pool_user_count():
    conn = _connect()
    n = conn.execute("SELECT COUNT(DISTINCT user_id) FROM pooled_purchases").fetchone()[0]
    conn.close()
    return n


def pool_item_user_count(item):
    conn = _connect()
    n = conn.execute("SELECT COUNT(DISTINCT user_id) FROM pooled_purchases WHERE item = ?", (item,)).fetchone()[0]
    conn.close()
    return n


# ---- LLM cache and usage
def match_cache_get(query, item):
    conn = _connect()
    row = conn.execute("SELECT score, reason FROM llm_cache WHERE query = ? AND item = ?", (query, item)).fetchone()
    conn.close()
    return (row["score"], row["reason"]) if row else None


def match_cache_put(query, item, score, reason):
    conn = _connect()
    conn.execute("INSERT OR REPLACE INTO llm_cache (query, item, score, reason) VALUES (?, ?, ?, ?)",
                 (query, item, score, reason))
    conn.commit()
    conn.close()


def log_llm_usage(day, model, input_tokens, output_tokens):
    conn = _connect()
    conn.execute("INSERT INTO llm_usage (day, model, input_tokens, output_tokens) VALUES (?, ?, ?, ?)",
                 (day, model, input_tokens, output_tokens))
    conn.commit()
    conn.close()


def llm_calls_on(day):
    conn = _connect()
    n = conn.execute("SELECT COUNT(*) FROM llm_usage WHERE day = ?", (day,)).fetchone()[0]
    conn.close()
    return n


def llm_usage_totals():
    conn = _connect()
    row = conn.execute("SELECT COUNT(*), COALESCE(SUM(input_tokens), 0), COALESCE(SUM(output_tokens), 0) "
                       "FROM llm_usage").fetchone()
    conn.close()
    return tuple(row)


# ---- intake and mandates
def save_intake(intake_id, user_id, text, status, draft_json):
    conn = _connect()
    conn.execute("INSERT INTO intakes (id, user_id, text, status, draft_json) VALUES (?, ?, ?, ?, ?)",
                 (intake_id, user_id, text, status, draft_json))
    conn.commit()
    conn.close()


def get_intake(intake_id):
    conn = _connect()
    row = conn.execute("SELECT * FROM intakes WHERE id = ?", (intake_id,)).fetchone()
    conn.close()
    return row


def set_intake_status(intake_id, status):
    conn = _connect()
    conn.execute("UPDATE intakes SET status = ? WHERE id = ?", (status, intake_id))
    conn.commit()
    conn.close()


def save_mandate(mandate_id, user_id, mandate_json):
    conn = _connect()
    conn.execute("INSERT INTO mandates (mandate_id, user_id, mandate_json, status) VALUES (?, ?, ?, 'active')",
                 (mandate_id, user_id, mandate_json))
    conn.commit()
    conn.close()


# ---- idempotency
def get_response(request_id):
    conn = _connect()
    row = conn.execute("SELECT fingerprint, response_json FROM responses WHERE request_id = ?",
                       (request_id,)).fetchone()
    conn.close()
    return row


def save_response(request_id, fingerprint, response_json):
    conn = _connect()
    conn.execute("INSERT OR IGNORE INTO responses (request_id, fingerprint, response_json) VALUES (?, ?, ?)",
                 (request_id, fingerprint, response_json))
    conn.commit()
    conn.close()


# ---- payees, payments, and the dispute trail
def add_authorised_pa(pa_id):
    conn = _connect()
    conn.execute("INSERT OR IGNORE INTO authorised_pas (pa_id) VALUES (?)", (pa_id,))
    conn.commit()
    conn.close()


def is_authorised_pa(pa_id):
    conn = _connect()
    row = conn.execute("SELECT 1 FROM authorised_pas WHERE pa_id = ?", (pa_id,)).fetchone()
    conn.close()
    return row is not None


def set_payment(request_id, source):
    # Plain INSERT, never REPLACE: the recorded payment source is the anchor
    # refunds are locked to, so it must be write-once. A second "paid" report
    # raises IntegrityError instead of silently overwriting the source.
    conn = _connect()
    conn.execute("INSERT INTO payments (request_id, source, status) VALUES (?, ?, 'paid')",
                 (request_id, source))
    conn.commit()
    conn.close()


def get_payment_source(request_id):
    conn = _connect()
    row = conn.execute("SELECT source FROM payments WHERE request_id = ?", (request_id,)).fetchone()
    conn.close()
    return row["source"] if row else None


def events_for(request_id):
    """Report outcomes recorded for a request, oldest first. The /report
    state machine and clearance-reissue guard are derived from this trail."""
    conn = _connect()
    rows = conn.execute("SELECT kind FROM events WHERE request_id = ? ORDER BY id",
                        (request_id,)).fetchall()
    conn.close()
    return [row["kind"] for row in rows]


def delete_user_purchases(user_id):
    conn = _connect()
    conn.execute("DELETE FROM purchases WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()


def add_event(request_id, kind, reason_code=None, detail=None, tat_deadline=None):
    conn = _connect()
    conn.execute("INSERT INTO events (request_id, ts, kind, reason_code, detail, tat_deadline) "
                 "VALUES (?, ?, ?, ?, ?, ?)",
                 (request_id, datetime.now().isoformat(), kind, reason_code, detail, tat_deadline))
    conn.commit()
    conn.close()


def overdue_failures(now_iso):
    conn = _connect()
    rows = conn.execute(
        "SELECT e.request_id, e.reason_code, e.tat_deadline FROM events e "
        "WHERE e.kind = 'failed' AND e.tat_deadline IS NOT NULL AND e.tat_deadline < ? "
        "AND NOT EXISTS (SELECT 1 FROM events r WHERE r.request_id = e.request_id AND r.kind = 'refunded')",
        (now_iso,)).fetchall()
    conn.close()
    return rows

def failed_was_debited(request_id):
    """True if a failed report said money was debited (so a refund is owed)."""
    conn = _connect()
    row = conn.execute(
        "SELECT 1 FROM events WHERE request_id = ? AND kind = 'failed' "
        "AND tat_deadline IS NOT NULL", (request_id,)).fetchone()
    conn.close()
    return row is not None
