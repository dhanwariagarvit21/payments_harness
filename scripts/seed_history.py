"""Seed u1's purchase history for the demo.

Safe to re-run and safe to run in any order with gen_pool: it replaces only
u1's history rows and never resets the database (an earlier version reset
everything, silently wiping the pooled purchases gen_pool had generated).
"""
from harness import db

# (item, category, quantity, perishable, price, date)
HISTORY = [
    ("Body wash", "toiletries", 4, False, 20, "2026-06-05"),
    ("Body wash", "toiletries", 4, False, 20, "2026-07-05"),
    ("Body wash", "toiletries", 4, False, 20, "2026-08-05"),
    ("Body wash", "toiletries", 4, False, 20, "2026-09-05"),
    ("Body wash", "toiletries", 4, False, 20, "2026-10-05"),
    ("ThinkPad T14", "electronics", 1, False, 850, "2026-03-10"),
    ("Milk", "groceries", 2, True, 3, "2026-11-05"),
    ("Milk", "groceries", 2, True, 3, "2026-11-12"),
    ("Milk", "groceries", 2, True, 3, "2026-11-19"),
]


def main():
    db.init_db()
    db.add_authorised_pa("pa-demo")
    db.delete_user_purchases("u1")          # re-running must not duplicate history
    for item, cat, qty, per, price, ts in HISTORY:
        db.insert_purchase("u1", item, cat, qty, per, price, ts)
    print(f"seeded {len(HISTORY)} purchases for u1")


if __name__ == "__main__":
    main()
