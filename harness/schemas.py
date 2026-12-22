from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Decision(str, Enum):
    APPROVE = "approve"
    REAUTH = "reauth"
    BLOCK = "block"


# Unknown fields are rejected everywhere on the request path: a typo'd field
# (e.g. "cross_boder") must fail loudly, never silently drop a compliance flag.
STRICT = ConfigDict(extra="forbid")


class AllowedItem(BaseModel):
    model_config = STRICT

    name: str = Field(max_length=200)
    category: str = Field(max_length=100)
    quantity: int = Field(gt=0)
    max_unit_price: float = Field(gt=0)


class Mandate(BaseModel):
    model_config = STRICT

    user_id: str = Field(max_length=200)
    mandate_id: str = Field(default="default", max_length=200)
    max_per_purchase: float = Field(gt=0)
    total_budget: float = Field(gt=0)
    allowed_categories: list[str]
    expires_at: datetime
    allowed_items: list[AllowedItem] = Field(default_factory=list)


class Payee(BaseModel):
    model_config = STRICT

    merchant_id: str = Field(default="", max_length=200)
    mcc: str = Field(default="", max_length=20)
    pa_id: str = Field(default="", max_length=200)
    routing: str = Field(default="", max_length=100)
    is_marketplace: bool = False
    seller_onboarded: bool | None = None


class ChargeLine(BaseModel):
    model_config = STRICT

    label: str = Field(max_length=200)
    amount: float = Field(ge=0)


RAILS = {"upi", "card", "netbanking", "wallet"}
PAYMENT_KINDS = {"ad_hoc", "recurring"}


def _normalise_enum(value, allowed: set[str], field: str) -> str:
    """Accept case/separator variants ("CARD", "Recurring", "ad-hoc") by
    normalising them, and reject anything else. Free-text values compared
    case-sensitively downstream would let "Recurring" skip the e-mandate
    checks and "CARD" skip the ATM-PIN block."""
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string")
    normalised = value.strip().lower().replace("-", "_").replace(" ", "_")
    if normalised not in allowed:
        raise ValueError(f"{field} must be one of {sorted(allowed)}, got {value!r}")
    return normalised


class PurchaseRequest(BaseModel):
    model_config = STRICT

    request_id: str = Field(max_length=200)
    user_id: str = Field(max_length=200)
    user_query: str = Field(max_length=2000)
    item: str = Field(max_length=500)
    category: str = Field(max_length=100)
    merchant: str = Field(max_length=200)
    price: float = Field(gt=0)
    quantity: int = Field(default=1, gt=0)
    perishable: bool = False
    timestamp: datetime
    mandate: Mandate
    payee: Payee
    charges: list[ChargeLine] = Field(default_factory=list)
    rail: str = "upi"
    card_not_present: bool = True
    small_ppi: bool = False
    auth_factors: list[str] = Field(default_factory=list)
    payment_kind: str = "ad_hoc"
    umn: str | None = Field(default=None, max_length=200)
    pre_debit_notice_hours: float | None = None
    cross_border: bool = False
    cross_border_purpose: str | None = Field(default=None, max_length=200)
    invoice_ref: str | None = Field(default=None, max_length=200)
    device_trusted: bool | None = None

    @field_validator("rail", mode="before")
    @classmethod
    def _validate_rail(cls, value):
        return _normalise_enum(value, RAILS, "rail")

    @field_validator("payment_kind", mode="before")
    @classmethod
    def _validate_payment_kind(cls, value):
        return _normalise_enum(value, PAYMENT_KINDS, "payment_kind")

    @model_validator(mode="after")
    def _user_must_own_the_mandate(self):
        # A mandate authorises one user's spending; a request naming a
        # different user must not ride on it (budget/attempt counters are
        # keyed by mandate, history checks by user).
        if self.user_id != self.mandate.user_id:
            raise ValueError("user_id does not match mandate.user_id")
        return self


class Signal(BaseModel):
    model_config = STRICT

    name: str
    triggered: bool
    weight: float
    detail: str
    blocking: bool = False
    citation: str = ""


class DecisionResponse(BaseModel):
    model_config = STRICT

    request_id: str
    decision: Decision
    reason: str
    signals: list[Signal]
    directives: list[str] = []
    clearance: str | None = None
