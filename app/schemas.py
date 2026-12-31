from typing import List, Optional
from pydantic import BaseModel, Field

class LineItem(BaseModel):
    name: str
    quantity: float = 1.0
    unit_price: Optional[float] = None
    total_price: float

class ValidationResult(BaseModel):
    math_passed: bool
    expected_total: Optional[float] = None
    actual_total: Optional[float] = None
    status: str  # "PASS", "NEEDS_REVIEW", "INCOMPLETE"
    issues: List[str] = Field(default_factory=list)

class AnomalyResult(BaseModel):
    is_anomaly: bool
    risk_score: float
    reason: Optional[str] = None

class InvoiceResponse(BaseModel):
    merchant_name: Optional[str] = None
    invoice_date: Optional[str] = None
    currency: str = "INR"
    line_items: List[LineItem] = Field(default_factory=list)
    subtotal: Optional[float] = None
    tax: Optional[float] = None
    discount: Optional[float] = None
    total: Optional[float] = None
    payment_method: Optional[str] = None
    avg_ocr_confidence: float = 0.0
    validation: ValidationResult
    anomaly: Optional[AnomalyResult] = None
    processing_time_ms: float = 0.0