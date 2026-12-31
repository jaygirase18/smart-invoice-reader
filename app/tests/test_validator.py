from app.schemas import LineItem
from app.validator import validate_invoice


def test_math_passes_with_tax_added():
    res = validate_invoice(
        subtotal=100.0,
        tax=18.0,
        discount=0.0,
        total=118.0,
        line_items=[LineItem(name="Item A", total_price=100.0)],
        avg_ocr_confidence=0.95,
    )
    assert res.math_passed is True
    assert res.status == "PASS"
    assert res.issues == []


def test_math_passes_with_tax_included():
    res = validate_invoice(
        subtotal=60000.0,
        tax=5455.0,
        discount=0.0,
        total=60000.0,
        line_items=[],
        avg_ocr_confidence=0.92,
    )
    assert res.math_passed is True
    assert res.status == "PASS"


def test_math_fails_and_flags_review():
    res = validate_invoice(
        subtotal=100.0,
        tax=18.0,
        discount=0.0,
        total=150.0,  # Wrong total
        line_items=[],
        avg_ocr_confidence=0.90,
    )
    assert res.math_passed is False
    assert res.status == "NEEDS_REVIEW"
    assert any("mismatch" in issue.lower() for issue in res.issues)


def test_low_confidence_flags_review():
    res = validate_invoice(
        subtotal=100.0,
        tax=0.0,
        discount=0.0,
        total=100.0,
        line_items=[],
        avg_ocr_confidence=0.65,
    )
    assert res.math_passed is True
    assert res.status == "NEEDS_REVIEW"
    assert any("confidence" in issue.lower() for issue in res.issues)


def test_incomplete_data():
    res = validate_invoice(
        subtotal=None,
        tax=10.0,
        discount=None,
        total=110.0,
        line_items=[],
        avg_ocr_confidence=0.90,
    )
    assert res.math_passed is False
    assert res.status == "INCOMPLETE"