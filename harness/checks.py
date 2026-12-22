from harness.schemas import PurchaseRequest, Signal
from collections import Counter
from datetime import timedelta
from harness import db
from harness.textutil import tokens

def check_price_limit(req: PurchaseRequest) -> Signal:
    limit = req.mandate.max_per_purchase
    return Signal(
        name="price_over_limit",
        triggered=req.price > limit,
        weight=1.0,
        detail=f"price {req.price} vs per-purchase limit {limit}",
    )


def check_category(req: PurchaseRequest) -> Signal:
    allowed = req.mandate.allowed_categories
    return Signal(
        name="category_not_allowed",
        triggered=req.category not in allowed,
        weight=1.0,
        detail=f"category '{req.category}' vs allowed {allowed}",
    )


def check_expiry(req: PurchaseRequest) -> Signal:
    expires = req.mandate.expires_at
    return Signal(
        name="mandate_expired",
        triggered=req.timestamp > expires,
        weight=1.0,
        detail=f"request at {req.timestamp} vs mandate expiry {expires}",
    )
def check_new_item(req: PurchaseRequest) -> Signal:
    rows = db.category_rows(req.user_id, req.category)
    if not rows:
        return Signal(name="new_category", triggered=True, weight=1.0,
                       detail=f"user has never bought anything in '{req.category}'")
    if not any(r["item"] == req.item for r in rows):
        return Signal(name="new_item", triggered=True, weight=0.5,
                      detail=f"'{req.item}' is new, but the category is familiar")
    return Signal(name="new_item", triggered=False, weight=0.0, detail="item seen before")


def _avg_quantity(rows):
    return sum(r["quantity"] for r in rows) / len(rows)


def check_quantity_spike(req: PurchaseRequest) -> Signal:
    quantity = getattr(req, "quantity", 1)
    rows = db.category_rows(req.user_id, req.category)
    if not rows:
        return Signal(name="quantity_spike", triggered=False, weight=0.0, detail="no history")
    avg = _avg_quantity(rows)
    return Signal(name="quantity_spike", triggered=quantity > 1.5 * avg, weight=1.0,
                  detail=f"quantity {quantity} vs usual {avg:.1f}")


def check_quantity_drop(req: PurchaseRequest) -> Signal:
    quantity = getattr(req, "quantity", 1)
    rows = db.category_rows(req.user_id, req.category)
    if not rows:
        return Signal(name="quantity_drop", triggered=False, weight=0.0, detail="no history")
    avg = _avg_quantity(rows)
    return Signal(name="quantity_drop", triggered=quantity < 0.5 * avg, weight=1.0,
                  detail=f"quantity {quantity} vs usual {avg:.1f}")


def check_frequency(req: PurchaseRequest) -> Signal:
    if req.perishable:
        return Signal(name="purchase_frequency", triggered=False, weight=0.0,
                      detail="perishable: frequent buying is normal")
    rows = db.category_rows(req.user_id, req.category)
    if len(rows) < 3:
        return Signal(name="purchase_frequency", triggered=False, weight=0.0,
                      detail="not enough history to judge how often this user buys")
    per_month = Counter(r["ts"][:7] for r in rows)
    typical = sum(per_month.values()) / len(per_month)
    since = (req.timestamp - timedelta(days=30)).date().isoformat()
    recent = sum(1 for r in rows if r["ts"] >= since)
    return Signal(name="purchase_frequency", triggered=recent + 1 > 1.5 * typical, weight=1.0,
                  detail=f"this would be purchase number {recent + 1} in the last 30 days, but this user "
                         f"normally buys about {typical:.1f} per month in this category")
def check_budget(req: PurchaseRequest) -> Signal:
    mandate_id = getattr(req.mandate, "mandate_id", "default")
    spent = db.mandate_spent(mandate_id)
    total = req.mandate.total_budget
    return Signal(name="budget_exceeded", triggered=spent + req.price > total, weight=1.0,
                  detail=f"spent {spent} + this {req.price} vs budget {total}")

MIN_POOL_USERS = 50
RARE_SHARE = 0.01


def check_rarity(req: PurchaseRequest) -> Signal:
    total = db.pool_user_count()
    if total < MIN_POOL_USERS:
        return Signal(name="rare_item", triggered=False, weight=0.0,
                      detail="pool too small to judge")
    buyers = db.pool_item_user_count(req.item)
    share = buyers / total
    return Signal(name="rare_item", triggered=share < RARE_SHARE, weight=0.5,
                  detail=f"{buyers} of {total} pooled users ({share:.1%}) have bought '{req.item}'")
def check_allowed_item(req: PurchaseRequest) -> Signal:
    allowed = req.mandate.allowed_items
    if not allowed:
        return Signal(name="item_not_in_mandate", triggered=False, weight=0.0,
                      detail="mandate has no item list")
    wanted = tokens(req.item)
    for a in allowed:
        if a.category == req.category and tokens(a.name) <= wanted:
            unit = req.price / req.quantity
            over = req.quantity > a.quantity or unit > a.max_unit_price
            return Signal(name="item_not_in_mandate", triggered=over, weight=1.0,
                          detail=f"{req.quantity} at {unit:g} each vs mandate: up to {a.quantity} "
                                 f"at {a.max_unit_price:g} each")
    return Signal(name="item_not_in_mandate", triggered=True, weight=1.0,
                  detail=f"'{req.item}' is not on the mandate's item list")