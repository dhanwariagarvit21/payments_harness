import os
import tempfile
import threading

# The harness fails closed outside dev/test; this probe is a local demo.
os.environ.setdefault("HARNESS_ENV", "test")
os.environ.setdefault("HARNESS_DATA_REGION", "IN")
os.environ.setdefault("HARNESS_SIGNING_KEY", "probe-signing-key")
os.environ.setdefault("HARNESS_DB_PATH",
                      os.path.join(tempfile.mkdtemp(), "probe.db"))

import harness.main as main
from harness import audit, db
from tests.conftest import HISTORY
from tests.helpers import make_mandate, make_request

# Count clearances issued: the harness never charges anyone, so "at most one
# authorisation" is measured in ledger rows below, not bank charges.
clearances = []
_real_issue = audit.issue_clearance
audit.issue_clearance = lambda req: (clearances.append(req.request_id),
                                     _real_issue(req))[1]


def fresh():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "idem.db")
    db.init_db(reset=True)
    db.add_authorised_pa('pa-test')
    for item, cat, qty, per, price, ts in HISTORY:
        db.insert_purchase("u1", item, cat, qty, per, price, ts)
    clearances.clear()


def n(sql, args=()):
    conn = db._connect()
    value = conn.execute(sql, args).fetchone()[0]
    conn.close()
    return value


def run_threads(fns):
    barrier = threading.Barrier(len(fns))
    results, errors = [], []

    def wrap(fn):
        def inner():
            barrier.wait()
            try:
                results.append(fn())
            except Exception as e:
                errors.append(repr(e))
        return inner

    threads = [threading.Thread(target=wrap(fn)) for fn in fns]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results, errors


def report(title, decisions, rid, item):
    print(f"\n{title}")
    print(f"  decisions         : {decisions}      (want: all identical)")
    print(f"  clearances issued : {len(clearances)}      (fresh one per retry is OK; spend is reserved once)")
    print(f"  purchases rows    : {n('SELECT COUNT(*) FROM purchases WHERE item = ?', (item,))}      (want: at most 1)")
    print(f"  ledger rows       : {n('SELECT COUNT(*) FROM ledger WHERE request_id = ?', (rid,))}      (want: at most 1)")
    print(f"  attempts rows     : {n('SELECT COUNT(*) FROM attempts WHERE request_id = ?', (rid,))}      (want: exactly 1)")


# A. same approved request sent twice in sequence (perishable, so no frequency rule interferes)
fresh()
req = make_request("dupA", "Eggs", "groceries", 6, qty=2, perishable=True)
decisions = [main.evaluate(req).decision.value for _ in range(2)]
report("A. approved request sent twice, one after the other", decisions, "dupA", "Eggs")

# A2. same, but a non-perishable item
fresh()
req = make_request("dupA2", "ThinkPad X1", "electronics", 900)
decisions = [main.evaluate(req).decision.value for _ in range(2)]
report("A2. approved non-perishable request sent twice", decisions, "dupA2", "ThinkPad X1")

# B. a reauth request retried four times (a harmless retry loop)
fresh()
req = make_request("dupB", "MacBook Pro", "electronics", 1400)
decisions = [main.evaluate(req).decision.value for _ in range(4)]
report("B. over-limit request retried 4 times", decisions, "dupB", "MacBook Pro")

# C. the same approved request sent by 10 threads at once
fresh()
req = make_request("dupC", "Eggs", "groceries", 6, qty=2, perishable=True)
results, errors = run_threads([lambda: main.evaluate(req)] * 10)
report("C. approved request sent by 10 threads at once",
       sorted(r.decision.value for r in results), "dupC", "Eggs")
print(f"  errors            : {len(errors)}      (want: 0)")

# D. two DIFFERENT requests racing for the same small budget
overspent = 0
TRIALS = 20
for i in range(TRIALS):
    fresh()
    m = make_mandate("mD", total_budget=10, allowed_categories=["groceries"])
    ra = make_request(f"dA{i}", "Eggs", "groceries", 6, qty=2, perishable=True, mandate=m)
    rb = make_request(f"dB{i}", "Bread", "groceries", 6, qty=2, perishable=True, mandate=m)
    run_threads([lambda: main.evaluate(ra), lambda: main.evaluate(rb)])
    if db.mandate_spent("mD") > 10:
        overspent += 1
print(f"\nD. two requests racing a budget of 10 (each costs 6): overspent in {overspent}/{TRIALS} trials (want: 0)")