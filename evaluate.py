import json
import re
import time
from pathlib import Path
from typing import Any, Dict, Optional
import requests

API_URL = "http://127.0.0.1:8000/v1/extract"
DATASET_DIR = Path("cord_100")
MAX_SAMPLES = 10          # Increase to 100 for a full benchmark run
TOLERANCE = 1.0           # Allow minor rounding differences (e.g., IDR 1.0)


def parse_number(val: Any) -> float:
    """Parse numeric strings from CORD ground-truth JSON (e.g. '69,990' or '70.000')."""
    if val is None:
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    text = str(val).strip()
    if not text:
        return 0.0
    # Keep digits, dots, commas, and minus sign
    text = re.sub(r"[^\d.,-]", "", text)
    if not text:
        return 0.0
    # Handle formats like "69,990" or "70.000"
    if "," in text and "." in text:
        text = text.replace(",", "")
    elif "," in text:
        parts = text.split(",")
        text = "".join(parts) if all(len(p) == 3 for p in parts[1:]) else text.replace(",", ".")
    elif "." in text:
        parts = text.split(".")
        if all(len(p) == 3 for p in parts[1:]):
            text = "".join(parts)
    try:
        return float(text)
    except ValueError:
        return 0.0


def extract_ground_truth(gt_json: Dict[str, Any]) -> Dict[str, Optional[float]]:
    """
    Extract subtotal, tax, and total from CORD ground-truth JSON.
    Supports both raw CORD format ('valid_line') and simplified dict format.
    """
    gt: Dict[str, Optional[float]] = {"subtotal": None, "tax": None, "total": None}

    # Format 1: standard CORD JSON with 'gt_parse'
    gt_parse = gt_json.get("gt_parse")
    if isinstance(gt_parse, dict):
        sub = gt_parse.get("sub_total", {})
        tot = gt_parse.get("total", {})
        if isinstance(sub, dict):
            if "subtotal_price" in sub:
                gt["subtotal"] = parse_number(sub.get("subtotal_price"))
            if "tax_price" in sub:
                gt["tax"] = parse_number(sub.get("tax_price"))
        if isinstance(tot, dict) and "total_price" in tot:
            gt["total"] = parse_number(tot.get("total_price"))
        return gt

    # Format 2: simplified JSON with direct keys
    for key in ("subtotal", "tax", "total"):
        if key in gt_json and gt_json[key] is not None:
            gt[key] = parse_number(gt_json[key])
    return gt


def main() -> None:
    if not DATASET_DIR.exists():
        print(f"[ERROR] Dataset folder '{DATASET_DIR.resolve()}' not found.")
        return

    json_files = sorted(DATASET_DIR.glob("*.json"))[:MAX_SAMPLES]
    if not json_files:
        print(f"[ERROR] No .json ground-truth files found in '{DATASET_DIR}'.")
        return

    metrics = {
        "total": {"checked": 0, "correct": 0},
        "subtotal": {"checked": 0, "correct": 0},
        "tax": {"checked": 0, "correct": 0},
    }
    latencies = []
    confidences = []
    errors = 0

    print(f"Running benchmark on {len(json_files)} receipts from '{DATASET_DIR}'...\n")
    print(f"{'File':<18} | {'GT Total':>10} | {'Pred Total':>10} | {'Match':<6} | {'Time(s)':>7}")
    print("-" * 64)

    for jf in json_files:
        img_path = jf.with_suffix(".jpg")
        if not img_path.exists():
            img_path = jf.with_suffix(".png")
        if not img_path.exists():
            continue

        try:
            gt_data = json.loads(jf.read_text(encoding="utf-8"))
            gt = extract_ground_truth(gt_data)

            t0 = time.perf_counter()
            with open(img_path, "rb") as f:
                resp = requests.post(API_URL, files={"file": (img_path.name, f)}, timeout=180)
            elapsed = time.perf_counter() - t0

            if resp.status_code != 200:
                print(f"{img_path.name:<18} | {'HTTP ' + str(resp.status_code):>23} | {'FAIL':<6} | {elapsed:>7.1f}")
                errors += 1
                continue

            pred = resp.json()
            latencies.append(elapsed)
            confidences.append(float(pred.get("avg_ocr_confidence", 0.0) or 0.0))

            for field in ("total", "subtotal", "tax"):
                if gt[field] is not None and gt[field] > 0:
                    metrics[field]["checked"] += 1
                    pred_val = float(pred.get(field, 0.0) or 0.0)
                    if abs(pred_val - gt[field]) <= TOLERANCE:
                        metrics[field]["correct"] += 1

            gt_tot = gt["total"] if gt["total"] is not None else 0.0
            pred_tot = float(pred.get("total", 0.0) or 0.0)
            match = "YES" if (gt_tot > 0 and abs(pred_tot - gt_tot) <= TOLERANCE) else "NO"
            print(f"{img_path.name:<18} | {gt_tot:>10.2f} | {pred_tot:>10.2f} | {match:<6} | {elapsed:>7.1f}")

        except Exception as exc:
            print(f"{img_path.name:<18} | ERROR: {exc}")
            errors += 1

    print("\n" + "=" * 64)
    print("BENCHMARK SUMMARY (Smart Invoice Reader)")
    print("=" * 64)
    for field in ("total", "subtotal", "tax"):
        c = metrics[field]["checked"]
        ok = metrics[field]["correct"]
        acc = (ok / c * 100) if c else 0.0
        print(f"{field.capitalize():<10} Accuracy: {ok}/{c} ({acc:.1f}%)")

    if latencies:
        print(f"Avg Latency       : {sum(latencies)/len(latencies):.1f}s / receipt")
    if confidences:
        print(f"Avg OCR Confidence: {sum(confidences)/len(confidences)*100:.1f}%")
    print(f"Failed Requests   : {errors}")


if __name__ == "__main__":
    main()