import io
import json
import time
import traceback
import pymupdf
import pandas as pd
from docx import Document
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from PIL import Image
from pydantic import BaseModel

from app.ocr_engine import run_ocr
from app.extractor import extract_invoice_fields
from app.validator import validate_invoice
from app.anomaly import detect_anomaly
from app.database import (
    init_db,
    compute_file_hash,
    check_duplicate,
    save_invoice,
    list_invoices,
    update_invoice_status,
)

app = FastAPI(title="Smart Invoice Reader API", version="1.7.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup():
    init_db()


class StatusUpdateRequest(BaseModel):
    status: str  # e.g. "APPROVED", "REJECTED", "NEEDS_REVIEW", "PASS"


SUPPORTED_IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff", ".tif", ".gif"}
MAX_IMAGE_DIM = 1280


def safe_float(val, default: float = 0.0) -> float:
    """Safely extract a float even if the field is a dict like {'value': 12.34, 'confidence': 0.9}."""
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


def flatten_extracted_fields(extracted: dict) -> dict:
    """Ensure numeric fields are plain floats (not dicts) before validation/anomaly checks."""
    cleaned = dict(extracted)
    for key in ("subtotal", "tax", "discount", "total"):
        if key in cleaned:
            cleaned[key] = safe_float(cleaned.get(key))

    items = cleaned.get("line_items") or []
    if isinstance(items, list):
        clean_items = []
        for item in items:
            if isinstance(item, dict):
                item_copy = dict(item)
                for k in ("price", "amount", "total", "qty", "quantity", "unit_price"):
                    if k in item_copy:
                        item_copy[k] = safe_float(item_copy.get(k))
                clean_items.append(item_copy)
            else:
                clean_items.append(item)
        cleaned["line_items"] = clean_items
    return cleaned


def resize_and_encode_png(image: Image.Image) -> bytes:
    """Resize oversized images to speed up CPU OCR and encode as PNG bytes."""
    img = image.convert("RGB")
    if max(img.size) > MAX_IMAGE_DIM:
        img.thumbnail((MAX_IMAGE_DIM, MAX_IMAGE_DIM))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def pdf_to_png_bytes(pdf_bytes: bytes, page_index: int = 0, dpi: int = 150) -> bytes:
    """Render a PDF page to PNG bytes using PyMuPDF (no Poppler needed)."""
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    if len(doc) == 0:
        raise ValueError("Uploaded PDF has no pages.")
    page = doc.load_page(page_index)
    pix = page.get_pixmap(dpi=dpi)
    img = Image.open(io.BytesIO(pix.tobytes("png")))
    doc.close()
    return resize_and_encode_png(img)


def text_lines_to_ocr_boxes(lines: list[str]) -> list[dict]:
    """Wrap plain text lines into mock OCR boxes so extract_invoice_fields works identically."""
    boxes = []
    y = 10
    for line in lines:
        cleaned = line.strip()
        if not cleaned:
            continue
        boxes.append({
            "text": cleaned,
            "confidence": 1.0,
            "bbox": [[10, y], [400, y], [400, y + 20], [10, y + 20]],
        })
        y += 28
    return boxes


def normalize_ocr_result(ocr_result) -> tuple[list[dict], float]:
    """Ensure (ocr_boxes, avg_conf) tuple regardless of run_ocr return format."""
    if isinstance(ocr_result, tuple):
        return ocr_result
    confs = [safe_float(b.get("confidence", 0.0)) for b in ocr_result] if ocr_result else []
    avg_conf = sum(confs) / len(confs) if confs else 0.0
    return ocr_result, avg_conf


def extract_ocr_from_any_file(file_bytes: bytes, filename: str, content_type: str | None) -> tuple[list[dict], float]:
    """Accepts ANY file format and returns (ocr_boxes, avg_confidence)."""
    ext = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ""
    ctype = (content_type or "").lower()

    # 1. PDF -> render first page at 150 DPI, resize, and run OCR
    if ext == ".pdf" or "pdf" in ctype:
        img_bytes = pdf_to_png_bytes(file_bytes, page_index=0, dpi=150)
        return normalize_ocr_result(run_ocr(img_bytes))

    # 2. Image -> resize and run OCR
    if ext in SUPPORTED_IMAGE_TYPES or ctype.startswith("image/"):
        img = Image.open(io.BytesIO(file_bytes))
        return normalize_ocr_result(run_ocr(resize_and_encode_png(img)))

    # 3. Word Document (.docx)
    if ext == ".docx":
        doc = Document(io.BytesIO(file_bytes))
        lines = [p.text for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                lines.append(" | ".join(cell.text.strip() for cell in row.cells if cell.text.strip()))
        return text_lines_to_ocr_boxes(lines), 1.0

    # 4. Excel (.xlsx, .xls)
    if ext in {".xlsx", ".xls"}:
        df = pd.read_excel(io.BytesIO(file_bytes)).fillna("")
        lines = [" | ".join(str(v) for v in row if str(v).strip()) for row in df.values.tolist()]
        return text_lines_to_ocr_boxes(lines), 1.0

    # 5. CSV / TSV
    if ext in {".csv", ".tsv"}:
        sep = "\t" if ext == ".tsv" else ","
        df = pd.read_csv(io.BytesIO(file_bytes), sep=sep).fillna("")
        lines = [" | ".join(str(v) for v in row if str(v).strip()) for row in df.values.tolist()]
        return text_lines_to_ocr_boxes(lines), 1.0

    # 6. JSON
    if ext == ".json" or "json" in ctype:
        text = file_bytes.decode("utf-8", errors="ignore")
        try:
            text = json.dumps(json.loads(text), indent=2)
        except Exception:
            pass
        return text_lines_to_ocr_boxes(text.splitlines()), 1.0

    # 7. Fallback for any other file
    try:
        img = Image.open(io.BytesIO(file_bytes))
        return normalize_ocr_result(run_ocr(resize_and_encode_png(img)))
    except Exception:
        text = file_bytes.decode("utf-8", errors="ignore")
        lines = [ln for ln in text.splitlines() if ln.strip()]
        return text_lines_to_ocr_boxes(lines), (1.0 if lines else 0.0)


@app.get("/")
def health_check():
    return {"status": "ok", "service": "Smart Invoice Reader API"}


@app.get("/v1/invoices")
def get_invoices(limit: int = 100):
    return {"invoices": list_invoices(limit=limit)}


@app.patch("/v1/invoices/{invoice_id}/status")
def set_invoice_status(invoice_id: int, body: StatusUpdateRequest):
    allowed = {"PASS", "NEEDS_REVIEW", "APPROVED", "REJECTED"}
    new_status = body.status.upper().strip()
    if new_status not in allowed:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status '{new_status}'. Allowed: {sorted(allowed)}",
        )
    updated = update_invoice_status(invoice_id, new_status)
    if not updated:
        raise HTTPException(status_code=404, detail=f"Invoice #{invoice_id} not found.")
    return {"invoice_id": invoice_id, "status": new_status}


@app.post("/v1/extract")
async def extract_invoice(file: UploadFile = File(...)):
    start_time = time.perf_counter()

    try:
        raw_bytes = await file.read()
        if not raw_bytes:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")

        filename = file.filename or "upload"
        file_hash = compute_file_hash(raw_bytes)

        ocr_boxes, avg_conf = extract_ocr_from_any_file(
            raw_bytes,
            filename=filename,
            content_type=file.content_type,
        )

        extracted = flatten_extracted_fields(extract_invoice_fields(ocr_boxes))

        validation = validate_invoice(
            subtotal=extracted.get("subtotal", 0.0),
            tax=extracted.get("tax", 0.0),
            discount=extracted.get("discount", 0.0),
            total=extracted.get("total", 0.0),
            line_items=extracted.get("line_items", []),
            avg_ocr_confidence=safe_float(avg_conf),
        )

        anomaly = detect_anomaly(extracted)

        # Duplicate check against SQLite
        is_duplicate, duplicate_reason = check_duplicate(
            file_hash=file_hash,
            merchant_name=extracted.get("merchant_name"),
            total=safe_float(extracted.get("total", 0.0)),
            invoice_date=extracted.get("invoice_date"),
        )

        if is_duplicate and duplicate_reason:
            validation["status"] = "NEEDS_REVIEW"
            validation["is_valid"] = False
            issues = list(validation.get("issues", []))
            issues.insert(0, f"DUPLICATE_WARNING: {duplicate_reason}")
            validation["issues"] = issues

        invoice_id = save_invoice(
            filename=filename,
            file_hash=file_hash,
            extracted=extracted,
            validation=validation,
            avg_ocr_confidence=safe_float(avg_conf),
            is_duplicate=is_duplicate,
            duplicate_reason=duplicate_reason,
        )

        latency_ms = round((time.perf_counter() - start_time) * 1000, 2)

        return {
            "invoice_id": invoice_id,
            **extracted,
            "avg_ocr_confidence": round(safe_float(avg_conf), 4),
            "ocr_boxes": ocr_boxes,
            "validation": validation,
            "anomaly": anomaly,
            "is_duplicate": is_duplicate,
            "duplicate_reason": duplicate_reason,
            "status": validation.get("status", "NEEDS_REVIEW"),
            "processing_time_ms": latency_ms,
        }

    except HTTPException:
        raise
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail=f"Extraction failed: {type(exc).__name__}: {exc}",
        )