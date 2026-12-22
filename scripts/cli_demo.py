"""Ask a running harness about one purchase from the command line.

Start the server first (see README), then:
    python -m scripts.cli_demo "ThinkPad X1" 900 --category electronics
"""
import uuid
from datetime import datetime

import httpx
import typer
from rich.console import Console
from rich.markup import escape

from harness.schemas import Mandate, Payee, PurchaseRequest

app = typer.Typer()
console = Console()


@app.command()
def check(item: str, price: float, category: str = "electronics",
          url: str = "http://127.0.0.1:8000/evaluate"):
    req = PurchaseRequest(
        request_id=f"cli-{uuid.uuid4().hex[:8]}", user_id="u1",
        user_query=f"buy {item}", item=item, category=category,
        merchant="shop.example", price=price, timestamp=datetime.now(),
        mandate=Mandate(user_id="u1", mandate_id="m-cli", max_per_purchase=1000,
                        total_budget=2000,
                        allowed_categories=["electronics", "toiletries", "groceries"],
                        expires_at=datetime(2027, 12, 31)),
        payee=Payee(merchant_id="m-demo", mcc="5411", pa_id="pa-demo", routing="escrow"),
    )
    try:
        with httpx.Client(trust_env=False, timeout=10) as client:  # localhost: ignore proxy env
            r = client.post(url, json=req.model_dump(mode="json"))
    except httpx.HTTPError as e:
        console.print(f"[red]Could not reach the harness at {url}: {e}[/red]")
        console.print("Start it first — see 'Run it' in the README.")
        raise typer.Exit(1)
    if r.status_code != 200:
        console.print(f"[red]Harness returned {r.status_code}: {escape(r.text)}[/red]")
        raise typer.Exit(1)
    data = r.json()
    color = {"approve": "green", "reauth": "yellow", "block": "red"}.get(data["decision"], "white")
    console.print(f"[{color}]{data['decision'].upper()}[/{color}] {escape(data['reason'])}")


if __name__ == "__main__":
    app()
