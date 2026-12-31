import json
import os
import re

os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
os.environ["FLAGS_enable_pir_api"] = "0"

from paddleocr import PaddleOCR

def parse_amount(text: str):
    """Convert OCR number strings like '60,000', '60.000', or '-60.000' into a float."""
    cleaned = text.strip().replace(" ", "")
    sign = -1 if cleaned.startswith("-") else 1
    cleaned = cleaned.lstrip("-").replace(",", "")
    if re.fullmatch(r"\d+\.\d{3}", cleaned):
        cleaned = cleaned.replace(".", "")
    try:
        return sign * float(cleaned)
    except ValueError:
        return None

def extract_receipt_fields(lines):
    data = {
        "subtotal": None,
        "discount": None,
        "tax": None,
        "total": None,
        "payment_method": None,
        "math_validation": {}
    }

    for i, line in enumerate(lines):
        upper = line.upper()
        next_val = parse_amount(lines[i + 1]) if i + 1 < len(lines) else None

        if "SUBTOTAL" in upper and next_val is not None:
            data["subtotal"] = next_val
        elif "DISC" in upper and next_val is not None:
            data["discount"] = next_val
        elif "TAX" in upper and next_val is not None:
            data["tax"] = next_val
        elif upper == "TOTAL":
            for j in range(i + 1, min(i + 3, len(lines))):
                val = parse_amount(lines[j])
                if val is not None:
                    data["total"] = val
                    break
        elif "EDC" in upper or "CARD" in upper or "VISA" in upper or "MASTER" in upper:
            data["payment_method"] = line

    sub = data["subtotal"]
    total = data["total"]
    tax = data["tax"] or 0.0

    if sub is not None and total is not None:
        exact_match = abs(sub - total) < 1e-2
        tax_included_match = abs((sub + tax) - total) < 1e-2
        data["math_validation"] = {
            "subtotal_equals_total": exact_match,
            "subtotal_plus_tax_equals_total": tax_included_match,
            "status": "PASS (tax included)" if exact_match else ("PASS (tax added)" if tax_included_match else "CHECK REQUIRED")
        }
    else:
        data["math_validation"] = {"status": "INCOMPLETE DATA"}

    return data

if __name__ == "__main__":
    print("Loading PaddleOCR...")
    ocr = PaddleOCR(use_textline_orientation=True, lang="en", enable_mkldnn=False)

    print("Running OCR on sample_receipt.png...")
    results = ocr.predict("sample_receipt.png")

    lines = []
    for res in results:
        lines.extend(res.get("rec_texts", []))

    structured = extract_receipt_fields(lines)

    print("\n--- Structured Invoice JSON ---")
    print(json.dumps(structured, indent=2))

    with open("parsed_receipt.json", "w") as f:
        json.dump(structured, f, indent=2)
    print("\nSaved output to parsed_receipt.json")