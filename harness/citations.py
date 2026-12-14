
_C = {
    "price_over_limit": ("user mandate; PA MD 10(d) bars payment-mode caps, so limits come only from the user", True),
    "category_not_allowed": ("user mandate", True),
    "mandate_expired": ("user mandate", True),
    "budget_exceeded": ("user mandate", True),
    "item_not_in_mandate": ("user mandate", True),
    "fees_not_itemized": ("PA MD 10(c): extra charges shown to the payer before the transaction", True),
    "payee_not_authorised": ("design rule; PA MD 13(e) covers merchant ID and category code allotment, so check the PA against RBI's list", False),
    "funds_routing_unverified": ("PA MD 4(j) (gateway handles no funds) and 16 (escrow / InCA / OCA)", True),
    "marketplace_seller_not_onboarded": ("PA MD 13(f)", True),
    "card_data_in_request": ("PA MD Annexure 1, 2.1", True),
    "atm_pin_for_cnp": ("PA MD 10(e); Annexure 1, 2.2", True),
    "recurring_mandate_invalid": ("RBI e-mandate framework, not in the PA MD; verify separately", False),
    "cross_border_violation": ("PA MD 11(c), 11(d), 11(g)-(h)", True),
    "device_untrusted": ("design rule", False),
    "too_many_attempts": ("design rule", False),
}


def cite(name: str) -> str:
    text, verified = _C.get(name, ("design rule (user-behaviour tier)", False))
    return f"{text} [{'verified' if verified else 'not verified / design rule'}]"