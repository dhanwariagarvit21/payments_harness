"""One-command demo: python -m scripts.demo

Runs the scripted scenarios in-process against a throwaway database — no
server, no API key, no network. Approved purchases are "paid" through the
mock bank (which verifies the signed clearance) and reported back, exactly
like the real agent/PA flow. Exits non-zero if any scenario misses its
expected decision, so it doubles as a smoke test.
"""
import os
import sys
import tempfile

# Local demo only: declare the dev environment and a throwaway database
# before importing the app (the harness fails closed without these).
os.environ.setdefault("HARNESS_ENV", "development")
os.environ.setdefault("HARNESS_DATA_REGION", "IN")
os.environ.setdefault("HARNESS_DB_PATH",
                      os.path.join(tempfile.mkdtemp(), "demo.db"))

from fastapi.testclient import TestClient
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from harness import db
from harness.main import app
from mock_agent.agent import SCENARIOS
from mock_bank.bank import charge as pa_charge
from scripts.seed_history import HISTORY

console = Console()


def main() -> int:
    db.init_db(reset=True)
    db.add_authorised_pa("pa-demo")
    for item, cat, qty, per, price, ts in HISTORY:
        db.insert_purchase("u1", item, cat, qty, per, price, ts)

    client = TestClient(app)
    table = Table(title="Agentic Payments Harness — scripted scenarios")
    for column in ("", "Request", "Item", "Price", "Expected", "Decision"):
        table.add_column(column)

    failures = 0
    for req, expected in SCENARIOS:
        resp = client.post("/evaluate", json=req.model_dump(mode="json")).json()
        got = resp["decision"]
        if got == "approve":        # the agent, not the harness, pays through the licensed PA
            pa_charge(resp["clearance"], req.price, req.payee.merchant_id, req.request_id)
            client.post("/report", json={"request_id": req.request_id, "outcome": "paid",
                                         "payment_source": "upi:demo@bank"})
        ok = got == expected
        failures += not ok
        table.add_row(
            "[green]PASS[/green]" if ok else "[red]FAIL[/red]",
            req.request_id, escape(req.item), f"{req.price:g}", expected, got,
        )
        if not ok:
            console.print(f"  {req.request_id} reason: {escape(resp['reason'])}")

    console.print(table)
    console.print(f"{len(SCENARIOS) - failures}/{len(SCENARIOS)} scenarios as expected")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
