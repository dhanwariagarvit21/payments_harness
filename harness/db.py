import sqlite3

DB_PATH = "harness.db"


def _connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(reset: bool = False):
    conn = _connect()
    if reset:
        conn.execute("DROP TABLE IF EXISTS purchases")
        conn.execute("DROP TABLE IF EXISTS ledger")
        conn.execute("DROP TABLE IF EXISTS attempts")
        conn.execute("DROP TABLE IF EXISTS pooled_purchases")
        conn.execute("DROP TABLE IF EXISTS llm_cache")
        conn.execute("DROP TABLE IF EXISTS intakes")
        conn.execute("DROP TABLE IF EXISTS mandates")
        conn.execute("DROP TABLE IF EXISTS llm_usage")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS purchases (
            id INTEGER PRIMARY KEY,
            user_id TEXT, item TEXT, category TEXT,
            quantity INTEGER, perishable INTEGER,
            price REAL, ts TEXT
        )""")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS ledger (
            id INTEGER PRIMARY KEY,
            mandate_id TEXT, request_id TEXT, amount REAL
        )""")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS attempts (
            id INTEGER PRIMARY KEY,
            mandate_id TEXT, request_id TEXT, decision TEXT
        )""")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS pooled_purchases (
            id INTEGER PRIMARY KEY,
            user_id TEXT, item TEXT, category TEXT,
            quantity INTEGER, perishable INTEGER,
            price REAL, ts TEXT
        )""")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS llm_cache (
            query TEXT, item TEXT, score REAL, reason TEXT,
            PRIMARY KEY (query, item)
        )""")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS intakes (
            id TEXT PRIMARY KEY, user_id TEXT, text TEXT, status TEXT, draft_json TEXT
        )""")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS mandates (
            mandate_id TEXT PRIMARY KEY, user_id TEXT, mandate_json TEXT, status TEXT
        )""")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS llm_usage (
            id INTEGER PRIMARY KEY,
            day TEXT, model TEXT,
            input_tokens INTEGER, output_tokens INTEGER
        )""")
    conn.commit()
    conn.close()


def log_llm_usage(day, model, input_tokens, output_tokens):
    conn = _connect()
    conn.execute(
        "INSERT INTO llm_usage (day, model, input_tokens, output_tokens) VALUES (?, ?, ?, ?)",
        (day, model, input_tokens, output_tokens),
    )
    conn.commit()
    conn.close()


def llm_calls_on(day):
    conn = _connect()
    n = conn.execute("SELECT COUNT(*) FROM llm_usage WHERE day = ?", (day,)).fetchone()[0]
    conn.close()
    return n


def llm_usage_totals():
    conn = _connect()
    row = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(input_tokens), 0), COALESCE(SUM(output_tokens), 0) "
        "FROM llm_usage"
    ).fetchone()
    conn.close()
    return tuple(row)


def insert_purchase(user_id, item, category, quantity, perishable, price, ts):
    conn = _connect()
    conn.execute(
        "INSERT INTO purchases (user_id, item, category, quantity, perishable, price, ts) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (user_id, item, category, quantity, int(perishable), price, ts),
    )
    conn.commit()
    conn.close()


def record_purchase(req):
    quantity = getattr(req, "quantity", 1)
    perishable = getattr(req, "perishable", False)
    insert_purchase(req.user_id, req.item, req.category, quantity,
                    perishable, req.price, req.timestamp.date().isoformat())


def category_rows(user_id, category):
    conn = _connect()
    rows = conn.execute(
        "SELECT * FROM purchases WHERE user_id = ? AND category = ?",
        (user_id, category),
    ).fetchall()
    conn.close()
    return rows
def record_spend(mandate_id, request_id, amount):
    conn = _connect()
    conn.execute("INSERT INTO ledger (mandate_id, request_id, amount) VALUES (?, ?, ?)",
                 (mandate_id, request_id, amount))
    conn.commit()
    conn.close()


def mandate_spent(mandate_id):
    conn = _connect()
    total = conn.execute("SELECT COALESCE(SUM(amount), 0) FROM ledger WHERE mandate_id = ?",
                         (mandate_id,)).fetchone()[0]
    conn.close()
    return total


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

def clear_pool():
    conn = _connect()
    conn.execute("DELETE FROM pooled_purchases")
    conn.commit()
    conn.close()


def insert_pool_many(rows):
    """rows: (user_id, item, category, quantity, perishable, price, ts)"""
    conn = _connect()
    conn.executemany(
        "INSERT INTO pooled_purchases (user_id, item, category, quantity, perishable, price, ts) "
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
    n = conn.execute("SELECT COUNT(DISTINCT user_id) FROM pooled_purchases WHERE item = ?",
                     (item,)).fetchone()[0]
    conn.close()
    return n
def match_cache_get(query, item):
    conn = _connect()
    row = conn.execute("SELECT score, reason FROM llm_cache WHERE query = ? AND item = ?",
                       (query, item)).fetchone()
    conn.close()
    return (row["score"], row["reason"]) if row else None


def match_cache_put(query, item, score, reason):
    conn = _connect()
    conn.execute("INSERT OR REPLACE INTO llm_cache (query, item, score, reason) VALUES (?, ?, ?, ?)",
                 (query, item, score, reason))
    conn.commit()
    conn.close()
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
    conn.execute("INSERT INTO mandates (mandate_id, user_id, mandate_json, status) "
                 "VALUES (?, ?, ?, 'active')", (mandate_id, user_id, mandate_json))
    conn.commit()
    conn.close()