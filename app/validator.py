from typing import Any, Dict, List, Optional, Union


def _get_item_total(item: Union[dict, object]) -> float:
    """Safely extract total_price from either a dict or an object."""
    if isinstance(item, dict):
        return float(item.get("total_price", 0.0) or 0.0)
    return float(getattr(item, "total_price", 0.0) or 0.0)


def validate_invoice(
    line_items: Optional[List[Union[dict, object]]] = None,
    subtotal: Optional[float] = None,
    tax: float = 0.0,
    discount: float = 0.0,
    total: Optional[float] = None,
    avg_ocr_confidence: Optional[float] = None,
    tolerance: float = 1.0,
    **kwargs: Any,
) -> Dict:
    """
    Validate extracted invoice math and OCR confidence:
      1. Sum of line_items vs. subtotal
      2. subtotal + tax - discount vs. total
      3. Average OCR confidence check
    Handles line_items passed as either dicts or Pydantic/dataclass objects.
    """
    issues: List[str] = []

    items = line_items or []
    subtotal_val = float(subtotal or 0.0)
    tax_val = float(tax or 0.0)
    discount_val = float(discount or 0.0)
    total_val = float(total or 0.0)

    items_sum = round(sum(_get_item_total(item) for item in items), 2)

    if items and subtotal_val > 0 and abs(items_sum - subtotal_val) > tolerance:
        issues.append(
            f"Line items sum ({items_sum:.2f}) does not match subtotal ({subtotal_val:.2f})."
        )

    expected_total = round(subtotal_val + tax_val - discount_val, 2)
    if total_val > 0 and subtotal_val > 0 and abs(expected_total - total_val) > tolerance:
        issues.append(
            f"Expected total ({expected_total:.2f}) does not match extracted total ({total_val:.2f})."
        )

    if total_val <= 0:
        issues.append("Total amount is missing or zero.")

    if avg_ocr_confidence is not None and avg_ocr_confidence < 0.75:
        issues.append(f"Low OCR confidence ({avg_ocr_confidence * 100:.1f}%).")

    is_valid = len(issues) == 0

    return {
        "is_valid": is_valid,
        "status": "PASS" if is_valid else "NEEDS_REVIEW",
        "items_sum": items_sum,
        "expected_total": expected_total,
        "issues": issues,
    }