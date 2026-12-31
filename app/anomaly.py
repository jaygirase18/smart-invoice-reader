import numpy as np

# Exchange rates to normalize amounts to USD
EXCHANGE_RATES = {
    "USD": 1.0,
    "EUR": 1.08,
    "GBP": 1.27,
    "INR": 0.012,
    "IDR": 0.000063,
}


def safe_float(val, default: float = 0.0) -> float:
    """Safely extract a float even if the value is a dict like {'value': 12.34}."""
    if val is None:
        return default
    if isinstance(val, dict):
        for key in ("value", "amount", "total", "val", "raw"):
            if key in val and val[key] is not None:
                return safe_float(val[key], default)
        return default
    if isinstance(val, (int, float)):
        return float(val)
    try:
        cleaned = str(val).replace(",", "").strip()
        return float(cleaned) if cleaned else default
    except (ValueError, TypeError):
        return default


def normalize_to_usd(amount, currency: str = "USD") -> float:
    """Convert any amount safely to USD."""
    amt = safe_float(amount, 0.0)
    curr = str(currency or "USD").upper().strip()
    rate = EXCHANGE_RATES.get(curr, 1.0)
    return amt * rate


def build_features(total, tax, discount, currency: str = "USD") -> np.ndarray:
    """Build numeric feature vector for anomaly detection."""
    usd_total = max(normalize_to_usd(total, currency), 0.01)
    usd_tax = normalize_to_usd(tax, currency)
    usd_discount = normalize_to_usd(discount, currency)

    tax_ratio = usd_tax / usd_total
    discount_ratio = usd_discount / usd_total

    return np.array([[usd_total, tax_ratio, discount_ratio]], dtype=float)


def detect_anomaly(extracted: dict) -> dict:
    """
    Lightweight anomaly check on extracted invoice fields.
    Returns risk_score (0.0 to 1.0), is_anomaly (bool), and reason (str).
    """
    total = safe_float(extracted.get("total"))
    tax = safe_float(extracted.get("tax"))
    discount = safe_float(extracted.get("discount"))
    currency = extracted.get("currency") or "USD"

    X_test = build_features(total, tax, discount, currency)
    usd_total, tax_ratio, discount_ratio = X_test[0]

    reasons = []
    risk_score = 0.0

    if total <= 0:
        reasons.append("Total amount is zero or negative")
        risk_score += 0.5
    if tax_ratio > 0.35:
        reasons.append(f"Unusually high tax ratio ({tax_ratio:.1%})")
        risk_score += 0.3
    if discount_ratio > 0.50:
        reasons.append(f"Unusually high discount ratio ({discount_ratio:.1%})")
        risk_score += 0.3
    if usd_total > 10000:
        reasons.append(f"High total amount (${usd_total:,.2f} USD)")
        risk_score += 0.25

    risk_score = round(min(risk_score, 1.0), 3)
    is_anomaly = risk_score >= 0.5

    return {
        "is_anomaly": is_anomaly,
        "risk_score": risk_score,
        "reason": "; ".join(reasons) if reasons else "Normal invoice values",
    }