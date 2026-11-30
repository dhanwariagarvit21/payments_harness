import random
from datetime import date, timedelta

from harness import db

N_USERS = 800
rng = random.Random(42)          # fixed seed so results are reproducible
START = date(2025, 12, 1)

# category -> [(item, popularity weight, base price, perishable)]
CATALOG = {
    "electronics": [
        ("ThinkPad X1", 3, 900, False), ("ThinkPad T14", 3, 850, False),
        ("MacBook Pro", 2, 1400, False), ("Wireless mouse", 6, 25, False),
        ("USB-C cable", 8, 10, False), ("Gaming console", 0.1, 500, False),
    ],
    "toiletries": [
        ("Body wash", 10, 20, False), ("Shampoo", 8, 12, False),
        ("Toothpaste", 9, 4, False), ("Soap", 6, 3, False),
    ],
    "groceries": [
        ("Milk", 10, 3, True), ("Eggs", 8, 4, True),
        ("Bread", 8, 2, True), ("Bananas", 6, 2, True),
    ],
    "footwear": [
        ("Running shoes", 4, 80, False), ("Sandals", 3, 30, False),
        ("Sneakers", 4, 70, False),
    ],
    "books": [("Novel", 6, 12, False), ("Textbook", 3, 60, False)],
    "home": [("Desk lamp", 3, 25, False), ("Bedsheet set", 3, 40, False)],
    "gifts": [("Greeting card", 5, 4, False), ("Gift card", 0.02, 50, False)],
}


def gen_user(uid):
    rows = []
    for cat in rng.sample(list(CATALOG), 3):        # each user has 3 favourite categories
        items = CATALOG[cat]
        for _ in range(rng.randint(3, 12)):         # purchases per category per year
            item, _w, price, per = rng.choices(items, weights=[i[1] for i in items])[0]
            qty = rng.randint(1, 4) if (per or cat == "toiletries") else 1
            day = START + timedelta(days=rng.randint(0, 360))
            rows.append((uid, item, cat, qty, int(per), round(price * rng.uniform(0.9, 1.1), 2),
                         day.isoformat()))
    return rows


def main():
    db.init_db()
    db.clear_pool()
    rows = [r for i in range(N_USERS) for r in gen_user(f"p{i}")]
    db.insert_pool_many(rows)
    print(f"generated {len(rows)} purchases for {N_USERS} users\n")
    print("share of pooled users who ever bought each item:")
    for cat, items in CATALOG.items():
        for item, *_ in items:
            share = db.pool_item_user_count(item) / N_USERS
            flag = "  <- rare" if share < 0.01 else ""
            print(f"  {item:15s} {share:6.1%}{flag}")


if __name__ == "__main__":
    main()