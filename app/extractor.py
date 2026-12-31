import re
from typing import Dict, List, Optional, Tuple, Union


PAYMENT_KEYWORDS = (
    "edc", "cimb", "niaga", "visa", "mastercard", "card",
    "cash", "paid", "change", "debit", "credit", "upi",
    "gpay", "paytm", "bca", "mandiri", "qris", "transfer",
    "tender", "tunai", "kembali", "kembalian",
)

TOTAL_KEYWORDS = (
    "grand total", "grandtotal", "net total", "total bayar",
    "amount due", "balance due", "total due", "tagihan",
    "jumlah", "total", "tota1", "totai",
)
TOTAL_EXCLUDE_KEYWORDS = (
    "subtotal", "sub total", "sub-total", "sub.total",
    "qty", "item", "items", "pcs", "unit", "count",
    "change", "kembali", "kembalian", "cash", "tunai",
    "paid", "tender", "card", "visa", "mastercard", "edc",
    "debit", "credit", "bca", "mandiri", "cimb", "qris",
)

SUBTOTAL_KEYWORDS = (
    "subtotal", "sub total", "sub-total", "sub.total",
    "sub-ttl", "sub ttl", "su9 t8tal", "subt0tal",
)
TAX_KEYWORDS = ("tax", "vat", "gst", "cgst", "sgst", "ppn", "pb1", "pajak")
DISCOUNT_KEYWORDS = ("discount", "disc", "voucher", "rebate", "savings", "diskon")

NOISE_KEYWORDS = (
    "thank you", "welcome", "please come", "receipt", "invoice",
    "cashier", "operator", "table", "order", "no:", "tel:", "phone",
)


def parse_amount(raw: str) -> Optional[float]:
    """
    Parse numbers from receipts supporting both US/IN (1,234.56)
    and ID/EU (60.000 or 60.000,50) formats.
    """
    if not raw:
        return None

    cleaned = re.sub(r"[^\d.,-]", "", raw.strip())
    if not cleaned or cleaned in ("-", ".", ","):
        return None

    # Handle Indonesian/European thousands separator: e.g. 60.000 or 1.250.000
    if "." in cleaned and "," not in cleaned:
        parts = cleaned.split(".")
        if len(parts[-1]) == 3 and all(p.isdigit() for p in parts):
            cleaned = "".join(parts)
    # Handle comma thousands separator with dot decimal: e.g. 1,234.56
    elif "," in cleaned and "." in cleaned:
        if cleaned.rfind(".") > cleaned.rfind(","):
            cleaned = cleaned.replace(",", "")
        else:
            cleaned = cleaned.replace(".", "").replace(",", ".")
    # Handle single comma: e.g. 60,000 vs 12,50
    elif "," in cleaned:
        parts = cleaned.split(",")
        if len(parts[-1]) == 3:
            cleaned = "".join(parts)
        else:
            cleaned = cleaned.replace(",", ".")

    try:
        return float(cleaned)
    except ValueError:
        return None


def extract_last_amount(line: str, min_value: float = 0.0) -> Optional[float]:
    """Extract the rightmost monetary amount from a line (optionally >= min_value)."""
    matches = re.findall(
        r"-?\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?|-?\d+(?:[.,]\d{1,2})?", line
    )
    if not matches:
        return None
    for raw in reversed(matches):
        val = parse_amount(raw)
        if val is not None and abs(val) >= min_value:
            return val
    return None


def detect_currency(full_text: str) -> str:
    t = full_text.lower()
    if any(k in t for k in ("rp", "idr", "cimb niaga", "bca", "mandiri", "ppn", "pb1", "qris", "tunai", "kembali")):
        return "IDR"
    if any(k in t for k in ("₹", "inr", "rs.", "gst", "cgst", "sgst", "upi")):
        return "INR"
    if "€" in t or "eur" in t:
        return "EUR"
    if "£" in t or "gbp" in t:
        return "GBP"
    return "USD"


def is_payment_line(line: str) -> bool:
    l = line.lower()
    return any(k in l for k in PAYMENT_KEYWORDS)


def extract_merchant_name(lines: List[str]) -> Optional[str]:
    for line in lines[:5]:
        cleaned = line.strip()
        lower = cleaned.lower()
        if (
            len(cleaned) >= 3
            and not re.match(r"^[\d\s\-/:.,*#=@]+$", cleaned)
            and not any(k in lower for k in ("invoice", "receipt", "date", "tel", "phone", "npwp"))
        ):
            return cleaned
    return None


def extract_invoice_date(full_text: str) -> Optional[str]:
    patterns = [
        r"\b(\d{4}[-/]\d{2}[-/]\d{2})\b",
        r"\b(\d{1,2}[-/]\d{1,2}[-/]\d{2,4})\b",
        r"\b(\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{2,4})\b",
    ]
    for pat in patterns:
        match = re.search(pat, full_text, re.IGNORECASE)
        if match:
            return match.group(1)
    return None


def extract_invoice_fields(ocr_lines: Union[List[Union[str, Dict, List]], Tuple]) -> Dict:
    """
    Extract structured invoice fields from OCR tokens (even if wrapped in a tuple
    or nested inside lists) or plain text lines.
    """
    if isinstance(ocr_lines, tuple):
        ocr_lines = ocr_lines[0]

    items = ocr_lines
    while isinstance(items, list) and len(items) == 1 and isinstance(items[0], list):
        items = items[0]

    lines: List[str] = []
    for item in items:
        text = item.get("text", "") if isinstance(item, dict) else str(item)
        if text and text.strip():
            lines.append(text.strip())

    full_text = "\n".join(lines)

    merchant_name = extract_merchant_name(lines)
    invoice_date = extract_invoice_date(full_text)
    currency = detect_currency(full_text)
    has_large_amounts = bool(re.search(r"\b\d{1,3}[.,]\d{3}\b|\b\d{4,}\b", full_text))
    min_total = 100.0 if (currency == "IDR" or has_large_amounts) else 1.0

    subtotal: Optional[float] = None
    tax: float = 0.0
    discount: float = 0.0
    total_candidates: List[Tuple[int, float]] = []  # (priority, amount)
    payment_method: Optional[str] = None
    line_items: List[Dict] = []

    i = 0
    while i < len(lines):
        line = lines[i]
        lower = line.lower()
        next_line = lines[i + 1] if i + 1 < len(lines) else ""

        if is_payment_line(line) and payment_method is None:
            payment_method = line

        # 1. Subtotal (use min_total so OCR noise like "1-" is ignored)
        if any(k in lower for k in SUBTOTAL_KEYWORDS):
            amt = extract_last_amount(line, min_value=min_total)
            if amt is None and i > 0 and not any(k in lines[i - 1].lower() for k in TOTAL_KEYWORDS + TAX_KEYWORDS + SUBTOTAL_KEYWORDS):
                amt = extract_last_amount(lines[i - 1], min_value=min_total)
            if amt is None and next_line and not any(k in next_line.lower() for k in TOTAL_KEYWORDS + TAX_KEYWORDS):
                amt = extract_last_amount(next_line, min_value=min_total)
                if amt is not None:
                    i += 1
            if amt is not None:
                subtotal = abs(amt)
            i += 1
            continue

        # 2. Tax / VAT / GST / PPN / PB1
        if any(k in lower for k in TAX_KEYWORDS):
            amt = extract_last_amount(line, min_value=0.01)
            if amt is None and next_line:
                amt = extract_last_amount(next_line, min_value=0.01)
                if amt is not None:
                    i += 1
            if amt is not None:
                tax = abs(amt)
            i += 1
            continue

        # 3. Discount
        if any(k in lower for k in DISCOUNT_KEYWORDS) and not is_payment_line(line):
            amt = extract_last_amount(line, min_value=0.01)
            if amt is None and next_line:
                amt = extract_last_amount(next_line, min_value=0.01)
                if amt is not None:
                    i += 1
            if amt is not None:
                discount = abs(amt)
            i += 1
            continue

        # 4. Total (handle value-before-label only when CASH+CHANGE indicates cash tendered)
        if any(k in lower for k in TOTAL_KEYWORDS) and not any(ex in lower for ex in TOTAL_EXCLUDE_KEYWORDS):
            amt = extract_last_amount(line, min_value=min_total)
            if amt is None:
                # Look ahead up to 3 lines (skipping inline qty tags)
                for offset in range(1, 4):
                    if i + offset >= len(lines):
                        break
                    look = lines[i + offset]
                    look_lower = look.lower()
                    if any(q in look_lower for q in ("qty", "item", "pcs", "unit")):
                        continue
                    if any(ex in look_lower for ex in TOTAL_EXCLUDE_KEYWORDS):
                        break
                    candidate = extract_last_amount(look, min_value=min_total)
                    if candidate is not None:
                        # Check if this number is actually cash tendered (followed by CASH and a CHANGE line)
                        tail_text = " ".join(l.lower() for l in lines[i + offset + 1: i + offset + 4])
                        is_cash_tendered = (
                            any(c in tail_text for c in ("cash", "tunai", "paid"))
                            and any(ch in tail_text for ch in ("change", "kembali", "kembalian"))
                        )
                        prev_label = lines[i - 2].lower() if i >= 2 else ""
                        prev_is_disc_or_tax = any(k in prev_label for k in DISCOUNT_KEYWORDS + TAX_KEYWORDS)
                        if (
                            is_cash_tendered
                            and i > 0
                            and not prev_is_disc_or_tax
                            and not any(ex in lines[i - 1].lower() for ex in TOTAL_EXCLUDE_KEYWORDS)
                        ):
                            prev_amt = extract_last_amount(lines[i - 1], min_value=min_total)
                            if prev_amt is not None and prev_amt < candidate:
                                amt = prev_amt
                                break
                        amt = candidate
                        i += offset
                        break
                # Last resort: check 1 line above if nothing valid was found below
                if amt is None and i > 0 and not any(ex in lines[i - 1].lower() for ex in TOTAL_EXCLUDE_KEYWORDS):
                    amt = extract_last_amount(lines[i - 1], min_value=min_total)
            if amt is not None:
                priority = 2 if any(k in lower for k in ("grand total", "grandtotal", "net total", "total bayar", "amount due")) else 1
                total_candidates.append((priority, abs(amt)))
            i += 1
            continue

        # 5. Heuristic line-item extraction: "<name> <price>"
        if not is_payment_line(line) and not any(k in lower for k in NOISE_KEYWORDS):
            item_match = re.match(
                r"^(?:(\d+)\s*[xX]?\s+)?([A-Za-z][A-Za-z0-9\s&.,/-]{2,}?)\s+(\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)$",
                line,
            )
            if item_match:
                qty = int(item_match.group(1)) if item_match.group(1) else 1
                name = item_match.group(2).strip()
                price = parse_amount(item_match.group(3))
                if price is not None and price > 0:
                    unit_price = round(price / qty, 2) if qty > 0 else price
                    line_items.append({
                        "name": name,
                        "quantity": qty,
                        "unit_price": unit_price,
                        "total_price": price,
                    })
        i += 1

    # Pick highest-priority total candidate; break ties by taking the last one
    total: Optional[float] = None
    if total_candidates:
        best_priority = max(p for p, _ in total_candidates)
        total = [amt for p, amt in total_candidates if p == best_priority][-1]

    # Fallbacks / sanity checks for missing or garbled total
    expected_from_sub = round(subtotal + tax - discount, 2) if subtotal is not None else None
    if total is None and expected_from_sub is not None:
        total = expected_from_sub
    elif (
        expected_from_sub is not None
        and total is not None
        and total < expected_from_sub - 1.0
        and discount == 0.0
    ):
        # e.g. receipt_002.jpg where TOTAL TINNS grabbed 10000 instead of 28000
        total = expected_from_sub

    if subtotal is None and total is not None:
        subtotal = round(max(total - tax + discount, 0.0), 2)

    return {
        "merchant_name": merchant_name,
        "invoice_date": invoice_date,
        "currency": currency,
        "line_items": line_items,
        "subtotal": subtotal if subtotal is not None else 0.0,
        "tax": tax,
        "discount": discount,
        "total": total if total is not None else 0.0,
        "payment_method": payment_method,
    }