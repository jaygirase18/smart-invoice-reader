import hashlib
import json
import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

DB_PATH = "invoices.db"


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS invoices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT,
                file_hash TEXT,
                merchant_name TEXT,
                invoice_date TEXT,
                currency TEXT,
                subtotal REAL,
                tax REAL,
                discount REAL,
                total REAL,
                payment_method TEXT,
                avg_ocr_confidence REAL,
                status TEXT,
                is_duplicate INTEGER DEFAULT 0,
                duplicate_reason TEXT,
                issues_json TEXT,
                line_items_json TEXT,
                created_at TEXT
            )
            """
        )
        conn.commit()


def compute_file_hash(file_bytes: bytes) -> str:
    return hashlib.sha256(file_bytes).hexdigest()


def check_duplicate(
    file_hash: str,
    merchant_name: Optional[str],
    total: float,
    invoice_date: Optional[str],
) -> Tuple[bool, Optional[str]]:
    with get_conn() as conn:
        # 1. Exact file duplicate
        row = conn.execute(
            "SELECT id, filename FROM invoices WHERE file_hash = ? LIMIT 1",
            (file_hash,),
        ).fetchone()
        if row:
            return True, f"Exact file already uploaded (Invoice #{row['id']}: {row['filename']})"

        # 2. Content duplicate (same merchant + total + date, if available)
        if merchant_name and total > 0:
            if invoice_date:
                row = conn.execute(
                    """
                    SELECT id, filename FROM invoices
                    WHERE LOWER(merchant_name) = LOWER(?)
                      AND ABS(total - ?) < 0.01
                      AND invoice_date = ?
                    LIMIT 1
                    """,
                    (merchant_name, total, invoice_date),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT id, filename FROM invoices
                    WHERE LOWER(merchant_name) = LOWER(?)
                      AND ABS(total - ?) < 0.01
                    LIMIT 1
                    """,
                    (merchant_name, total),
                ).fetchone()
            if row:
                return True, f"Possible duplicate of Invoice #{row['id']} ({merchant_name}, {total})"

    return False, None


def save_invoice(
    filename: str,
    file_hash: str,
    extracted: Dict[str, Any],
    validation: Dict[str, Any],
    avg_ocr_confidence: float,
    is_duplicate: bool,
    duplicate_reason: Optional[str],
) -> int:
    status = "NEEDS_REVIEW" if is_duplicate else validation.get("status", "NEEDS_REVIEW")
    issues = list(validation.get("issues", []))
    if is_duplicate and duplicate_reason:
        issues.insert(0, f"DUPLICATE_WARNING: {duplicate_reason}")

    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO invoices (
                filename, file_hash, merchant_name, invoice_date, currency,
                subtotal, tax, discount, total, payment_method,
                avg_ocr_confidence, status, is_duplicate, duplicate_reason,
                issues_json, line_items_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                filename,
                file_hash,
                extracted.get("merchant_name"),
                extracted.get("invoice_date"),
                extracted.get("currency", "USD"),
                float(extracted.get("subtotal", 0.0) or 0.0),
                float(extracted.get("tax", 0.0) or 0.0),
                float(extracted.get("discount", 0.0) or 0.0),
                float(extracted.get("total", 0.0) or 0.0),
                extracted.get("payment_method"),
                float(avg_ocr_confidence or 0.0),
                status,
                1 if is_duplicate else 0,
                duplicate_reason,
                json.dumps(issues),
                json.dumps(extracted.get("line_items", [])),
                datetime.now().isoformat(timespec="seconds"),
            ),
        )
        conn.commit()
        return cur.lastrowid


def list_invoices(limit: int = 100) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM invoices ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d["issues"] = json.loads(d.pop("issues_json") or "[]")
            d["line_items"] = json.loads(d.pop("line_items_json") or "[]")
            d["is_duplicate"] = bool(d["is_duplicate"])
            result.append(d)
        return result


def update_invoice_status(invoice_id: int, new_status: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE invoices SET status = ? WHERE id = ?",
            (new_status, invoice_id),
        )
        conn.commit()
        return cur.rowcount > 0