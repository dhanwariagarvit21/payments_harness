import os

from harness import db

db.init_db()
calls, tokens_in, tokens_out = db.llm_usage_totals()
print(f"calls: {calls}   input tokens: {tokens_in}   output tokens: {tokens_out}")

def price_per_million(name):
    value = os.environ.get(name, "0").strip()
    if not value or value in {"...", "null", "none"}:
        return 0.0
    try:
        price = float(value)
        return price if price >= 0 else 0.0
    except ValueError:
        return 0.0


price_in = price_per_million("PRICE_IN_PER_MTOK")
price_out = price_per_million("PRICE_OUT_PER_MTOK")
if (price_in or price_out) and calls:
    cost = tokens_in / 1e6 * price_in + tokens_out / 1e6 * price_out
    per_call = cost / calls
    print(f"estimated spend: ${cost:.4f}   average per call: ${per_call:.5f}")
    print(f"calls left in a $5 budget: about {int((5 - cost) / per_call)}")
else:
    print("set PRICE_IN_PER_MTOK and PRICE_OUT_PER_MTOK to see dollars")