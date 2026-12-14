from datetime import datetime
from enum import Enum
from pydantic import BaseModel, Field


class Decision(str, Enum):
    APPROVE = "approve"
    REAUTH = "reauth"
    BLOCK = "block"


class AllowedItem(BaseModel):
    name: str
    category: str
    quantity: int = Field(gt=0)
    max_unit_price: float = Field(gt=0)


class Mandate(BaseModel):
    user_id: str
    mandate_id: str = "default"
    max_per_purchase: float
    total_budget: float
    allowed_categories: list[str]
    expires_at: datetime
    allowed_items: list[AllowedItem] = Field(default_factory=list)


class Payee(BaseModel):
    merchant_id: str = ""
    mcc: str = ""
    pa_id: str = ""            
    routing: str = ""          
    is_marketplace: bool = False
    seller_onboarded: bool | None = None


class ChargeLine(BaseModel):
    label: str
    amount: float = Field(ge=0)


class PurchaseRequest(BaseModel):
    request_id: str
    user_id: str
    user_query: str
    item: str
    category: str
    merchant: str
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
    umn: str | None = None
    pre_debit_notice_hours: float | None = None
    cross_border: bool = False
    cross_border_purpose: str | None = None
    invoice_ref: str | None = None
    device_trusted: bool | None = None


class Signal(BaseModel):
    name: str
    triggered: bool
    weight: float
    detail: str
    blocking: bool = False
    citation: str = ""


class DecisionResponse(BaseModel):
    request_id: str
    decision: Decision
    reason: str
    signals: list[Signal]
    directives: list[str] = []
    clearance: str | None = None