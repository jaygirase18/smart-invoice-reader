import hashlib
import io
import json
import sqlite3
from pathlib import Path

import pandas as pd
import requests
import streamlit as st
from PIL import Image, ImageDraw

API_URL = "http://127.0.0.1:8000/v1/extract"
API_HEALTH_URL = "http://127.0.0.1:8000/docs"
REQUEST_TIMEOUT = 300  # seconds
SAMPLE_DIR = Path("cord_100")
DB_PATH = Path("invoices.db")

st.set_page_config(
    page_title="Smart Invoice Reader",
    page_icon="🧾",
    layout="wide",
    initial_sidebar_state="collapsed",
)


# ==========================================
# SQLITE PERSISTENCE (WITH DEDUP HASH)
# ==========================================
def init_db() -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS approved_invoices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_hash TEXT,
                file TEXT,
                vendor TEXT,
                date TEXT,
                currency TEXT,
                subtotal REAL,
                tax REAL,
                discount REAL,
                total REAL,
                payment_method TEXT,
                ocr_confidence TEXT,
                risk_score REAL,
                status TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        # Migrate existing DBs safely if file_hash column is missing
        cols = [r[1] for r in conn.execute("PRAGMA table_info(approved_invoices)").fetchall()]
        if "file_hash" not in cols:
            conn.execute("ALTER TABLE approved_invoices ADD COLUMN file_hash TEXT")
        conn.commit()


def load_invoices_from_db() -> list[dict]:
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT id, file_hash, file, vendor, date, currency, subtotal, tax,
                   discount, total, payment_method, ocr_confidence, risk_score, status
            FROM approved_invoices
            ORDER BY id DESC
            """
        ).fetchall()
    return [
        {
            "ID": r["id"],
            "File": r["file"],
            "Vendor": r["vendor"],
            "Date": r["date"],
            "Currency": r["currency"],
            "Subtotal": r["subtotal"],
            "Tax": r["tax"],
            "Discount": r["discount"],
            "Total": r["total"],
            "Payment Method": r["payment_method"],
            "OCR Confidence": r["ocr_confidence"],
            "Risk Score": r["risk_score"],
            "Status": r["status"],
            "_hash": r["file_hash"] or "",
        }
        for r in rows
    ]


def hash_exists_in_db(file_hash: str) -> bool:
    if not file_hash:
        return False
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute(
            "SELECT 1 FROM approved_invoices WHERE file_hash = ? LIMIT 1",
            (file_hash,),
        ).fetchone()
    return row is not None


def save_invoice_to_db(record: dict, file_hash: str = "") -> bool:
    """Save invoice to SQLite. Returns False if duplicate hash already exists."""
    if file_hash and hash_exists_in_db(file_hash):
        return False
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            INSERT INTO approved_invoices (
                file_hash, file, vendor, date, currency, subtotal, tax, discount, total,
                payment_method, ocr_confidence, risk_score, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                file_hash,
                record.get("File", ""),
                record.get("Vendor", "Unknown"),
                record.get("Date", ""),
                record.get("Currency", "USD"),
                float(record.get("Subtotal", 0.0)),
                float(record.get("Tax", 0.0)),
                float(record.get("Discount", 0.0)),
                float(record.get("Total", 0.0)),
                record.get("Payment Method", ""),
                record.get("OCR Confidence", "0.0%"),
                float(record.get("Risk Score", 0.0)),
                record.get("Status", "UNKNOWN"),
            ),
        )
        conn.commit()
    return True


def delete_invoice_from_db(invoice_id: int) -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("DELETE FROM approved_invoices WHERE id = ?", (invoice_id,))
        conn.commit()


def clear_invoices_db() -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("DELETE FROM approved_invoices")
        conn.commit()


def check_api_health() -> bool:
    try:
        r = requests.get(API_HEALTH_URL, timeout=1.5)
        return r.status_code < 500
    except requests.RequestException:
        return False


def compute_md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


init_db()

# ==========================================
# SESSION STATE
# ==========================================
if "app_started" not in st.session_state:
    st.session_state["app_started"] = False
if "results_cache" not in st.session_state:
    st.session_state["results_cache"] = {}
if "bulk_results" not in st.session_state:
    st.session_state["bulk_results"] = []
if "active_sample" not in st.session_state:
    st.session_state["active_sample"] = None
if "active_page" not in st.session_state:
    st.session_state["active_page"] = "1. Review & Test Studio"

# ==========================================
# CUSTOM STYLING
# ==========================================
st.markdown(
    """
    <style>
    .block-container {
        padding-top: 3.8rem !important;
        padding-bottom: 2.5rem !important;
    }

    /* Compact, centered landing hero that fits cleanly in one viewport */
    .hero-wrap {
        max-width: 820px;
        margin: 1.5vh auto 1.6rem auto;
        text-align: center;
        padding: 2.6rem 2rem;
        border-radius: 20px;
        background: radial-gradient(circle at top, rgba(59,130,246,0.18), rgba(17,24,39,0.95) 70%);
        border: 1px solid rgba(75,85,99,0.55);
        box-shadow: 0 24px 60px rgba(0, 0, 0, 0.45);
    }
    .hero-badge {
        display: inline-block;
        padding: 5px 14px;
        border-radius: 999px;
        font-size: 0.76rem;
        font-weight: 600;
        letter-spacing: 0.06em;
        text-transform: uppercase;
        color: #93c5fd;
        background: rgba(59, 130, 246, 0.14);
        border: 1px solid rgba(96, 165, 250, 0.35);
        margin-bottom: 1rem;
    }
    .hero-title {
        font-size: 3.2rem;
        font-weight: 800;
        letter-spacing: -0.03em;
        margin: 0 0 0.65rem 0;
        background: linear-gradient(90deg, #f9fafb, #93c5fd, #a7f3d0);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
    }
    .hero-sub {
        font-size: 1.05rem;
        color: #cbd5e1;
        line-height: 1.6;
        max-width: 600px;
        margin: 0 auto;
    }
    .feat-card {
        background: #111827;
        border: 1px solid #1f2937;
        border-radius: 14px;
        padding: 1.2rem 1.3rem;
        height: 100%;
    }
    .feat-title {
        font-size: 0.98rem;
        font-weight: 700;
        color: #f3f4f6;
        margin-bottom: 0.35rem;
    }
    .feat-desc {
        font-size: 0.85rem;
        color: #9ca3af;
        line-height: 1.45;
    }
    .status-pill-online {
        display: inline-block;
        padding: 4px 10px;
        border-radius: 999px;
        font-size: 0.78rem;
        font-weight: 600;
        background: #14532d;
        color: #dcfce7;
        border: 1px solid #22c55e;
    }
    .status-pill-offline {
        display: inline-block;
        padding: 4px 10px;
        border-radius: 999px;
        font-size: 0.78rem;
        font-weight: 600;
        background: #7f1d1d;
        color: #fee2e2;
        border: 1px solid #ef4444;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


# ==========================================
# HELPERS
# ==========================================
def draw_ocr_overlay(
    image: Image.Image,
    ocr_boxes: list[dict],
    min_conf: float = 0.0,
    show_labels: bool = False,
) -> Image.Image:
    annotated = image.convert("RGBA")
    overlay = Image.new("RGBA", annotated.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    for box_info in ocr_boxes:
        conf = float(box_info.get("confidence", 0.0))
        if conf < min_conf:
            continue

        pts = box_info.get("bbox") or box_info.get("box")
        if not pts or not isinstance(pts, list):
            continue

        polygon = [
            tuple(p) for p in pts if isinstance(p, (list, tuple)) and len(p) == 2
        ]
        if len(polygon) < 4:
            continue

        if conf >= 0.90:
            outline, fill = (34, 197, 94, 255), (34, 197, 94, 45)
        elif conf >= 0.75:
            outline, fill = (245, 158, 11, 255), (245, 158, 11, 50)
        else:
            outline, fill = (239, 68, 68, 255), (239, 68, 68, 60)

        draw.polygon(polygon, fill=fill, outline=outline)

        if show_labels:
            x, y = polygon[0]
            draw.text((x, max(0, y - 12)), f"{conf:.0%}", fill=outline)

    return Image.alpha_composite(annotated, overlay).convert("RGB")


def render_math_reconciliation_bar(
    subtotal: float,
    tax: float,
    discount: float,
    actual_total: float,
    currency: str,
) -> bool:
    expected_total = round(subtotal + tax - discount, 2)
    diff = round(actual_total - expected_total, 2)
    is_balanced = abs(diff) < 0.01

    badge_bg = "#14532d" if is_balanced else "#7f1d1d"
    badge_border = "#22c55e" if is_balanced else "#ef4444"
    badge_text = "✓ Balanced (Δ 0.00)" if is_balanced else f"✗ Mismatch (Δ {diff:+,.2f})"

    html = f"""
    <div style="
        background: #111827;
        border: 1px solid #374151;
        border-radius: 10px;
        padding: 14px 18px;
        margin: 10px 0 18px 0;
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        justify-content: space-between;
        gap: 10px;
        font-family: ui-sans-serif, system-ui, sans-serif;
    ">
        <div style="display:flex; flex-wrap:wrap; align-items:center; gap:8px; font-size:0.95rem; color:#e5e7eb;">
            <span style="background:#1f2937; padding:4px 10px; border-radius:6px;">
                Subtotal <strong>{subtotal:,.2f}</strong>
            </span>
            <span>+</span>
            <span style="background:#1f2937; padding:4px 10px; border-radius:6px;">
                Tax <strong>{tax:,.2f}</strong>
            </span>
            <span>−</span>
            <span style="background:#1f2937; padding:4px 10px; border-radius:6px;">
                Discount <strong>{discount:,.2f}</strong>
            </span>
            <span>=</span>
            <span style="background:#1f2937; border:1px solid #4b5563; padding:4px 10px; border-radius:6px;">
                Expected <strong>{expected_total:,.2f} {currency}</strong>
            </span>
            <span style="color:#9ca3af;">vs</span>
            <span style="background:#1f2937; border:1px solid #4b5563; padding:4px 10px; border-radius:6px;">
                Actual <strong>{actual_total:,.2f} {currency}</strong>
            </span>
        </div>
        <div style="
            background: {badge_bg};
            border: 1px solid {badge_border};
            color: #f9fafb;
            padding: 5px 12px;
            border-radius: 999px;
            font-weight: 600;
            font-size: 0.85rem;
            white-space: nowrap;
        ">
            {badge_text}
        </div>
    </div>
    """
    st.markdown(html, unsafe_allow_html=True)
    return is_balanced


def call_extract_api(file_bytes: bytes, filename: str, mime_type: str) -> dict:
    response = requests.post(
        API_URL,
        files={"file": (filename, file_bytes, mime_type)},
        timeout=REQUEST_TIMEOUT,
    )
    response.raise_for_status()
    return response.json()


def to_excel_bytes(df: pd.DataFrame) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Invoices")
    return buf.getvalue()


# ==========================================
# LANDING SCREEN (OPENS FIRST)
# ==========================================
if not st.session_state["app_started"]:
    st.markdown(
        """
        <style>
        [data-testid="stSidebar"], [data-testid="stSidebarNav"], [data-testid="collapsedControl"] {
            display: none !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    st.markdown(
        """
        <div class="hero-wrap">
            <div class="hero-badge">AI Document Intelligence · PaddleOCR</div>
            <h1 class="hero-title">Smart Invoice Reader</h1>
            <p class="hero-sub">
                Extract structured totals, taxes, discounts, and line items with
                confidence-colored bounding boxes, live math reconciliation,
                bulk queue processing, and persistent SQLite ledger exports.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    _, btn_col, _ = st.columns([1.4, 1.2, 1.4])
    with btn_col:
        if st.button("🚀 Launch Workspace", type="primary", use_container_width=True):
            st.session_state["app_started"] = True
            st.session_state["active_page"] = "1. Review & Test Studio"
            st.rerun()

    st.write("")
    c1, c2, c3 = st.columns(3)
    with c1:
        st.markdown(
            """
            <div class="feat-card">
                <div class="feat-title">🔍 XAI Visual Studio</div>
                <div class="feat-desc">Inspect confidence-colored OCR boxes, filter noisy tokens, and edit extracted fields & line items live.</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with c2:
        st.markdown(
            """
            <div class="feat-card">
                <div class="feat-title">⚡ Bulk Queue Processing</div>
                <div class="feat-desc">Process dozens of receipts with duplicate detection, progress tracking, and automatic SQLite saving.</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with c3:
        st.markdown(
            """
            <div class="feat-card">
                <div class="feat-title">📊 Analytics & Exports</div>
                <div class="feat-desc">Filter persistent spend by vendor, currency, or status, delete entries, and export to CSV, JSON, or Excel.</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    st.stop()


# ==========================================
# SIDEBAR NAVIGATION (AFTER LAUNCH)
# ==========================================
approved_records = load_invoices_from_db()
api_online = check_api_health()

st.sidebar.title("🧾 Smart Invoice Reader")
if api_online:
    st.sidebar.markdown('<span class="status-pill-online">● FastAPI Backend Online</span>', unsafe_allow_html=True)
else:
    st.sidebar.markdown('<span class="status-pill-offline">● FastAPI Backend Offline</span>', unsafe_allow_html=True)

st.sidebar.write("")
if st.sidebar.button("← Back to Home", use_container_width=True):
    st.session_state["app_started"] = False
    st.rerun()

st.sidebar.divider()
pages = [
    "1. Review & Test Studio",
    "2. Bulk Upload & Queue",
    "3. Approved History & Analytics",
]
page = st.sidebar.radio(
    "Workspace",
    pages,
    index=pages.index(st.session_state["active_page"]),
)
st.session_state["active_page"] = page

st.sidebar.divider()
st.sidebar.metric("Saved in SQLite DB", len(approved_records))
st.sidebar.metric("Cached OCR Results", len(st.session_state["results_cache"]))

if SAMPLE_DIR.exists():
    sample_files = sorted(
        [p for p in SAMPLE_DIR.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png")]
    )
    if sample_files:
        st.sidebar.divider()
        st.sidebar.caption("Quick Sample Loader")
        chosen_sample = st.sidebar.selectbox(
            "Sample from cord_100/",
            sample_files,
            format_func=lambda p: p.name,
        )
        if st.sidebar.button("Load Selected Sample", use_container_width=True):
            st.session_state["active_sample"] = str(chosen_sample)
            st.session_state["active_page"] = "1. Review & Test Studio"
            st.rerun()


# ==========================================
# PAGE 1: REVIEW & TEST STUDIO
# ==========================================
if page == "1. Review & Test Studio":
    st.title("Review & Test Studio")
    st.caption(
        "Inspect XAI bounding boxes, edit extracted fields or line items, verify math reconciliation, and save approved invoices to SQLite."
    )

    uploaded_file = st.file_uploader(
        "Upload a receipt image to analyze",
        type=["png", "jpg", "jpeg"],
        accept_multiple_files=False,
        key="testing_uploader",
    )

    file_bytes = None
    filename = None
    mime_type = "image/jpeg"

    if uploaded_file is not None:
        st.session_state["active_sample"] = None
        file_bytes = uploaded_file.getvalue()
        filename = uploaded_file.name
        mime_type = uploaded_file.type or "image/png"
    elif st.session_state["active_sample"]:
        sp = Path(st.session_state["active_sample"])
        if sp.exists():
            file_bytes = sp.read_bytes()
            filename = sp.name
            mime_type = "image/png" if sp.suffix.lower() == ".png" else "image/jpeg"

    if not file_bytes or not filename:
        st.info("Upload a receipt image above—or click **Load Selected Sample** in the sidebar—to start.")
        st.stop()

    file_hash = compute_md5(file_bytes)
    image = Image.open(io.BytesIO(file_bytes))
    file_key = f"test_{filename}_{file_hash}"

    if file_key not in st.session_state["results_cache"]:
        with st.spinner(f"Running OCR & extraction on {filename}..."):
            try:
                data = call_extract_api(file_bytes, filename, mime_type)
                st.session_state["results_cache"][file_key] = data
            except requests.RequestException as exc:
                err_detail = (
                    exc.response.text
                    if getattr(exc, "response", None) is not None
                    else str(exc)
                )
                st.error(f"API request failed: {err_detail}")
                st.stop()

    data = st.session_state["results_cache"][file_key]

    avg_conf = float(data.get("avg_ocr_confidence", 0.0))
    validation = data.get("validation", {}) or {}
    anomaly = data.get("anomaly", {}) or {}
    latency_s = float(data.get("processing_time_ms", 0.0)) / 1000.0
    status = validation.get("status", "UNKNOWN")

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("OCR Confidence", f"{avg_conf * 100:.1f}%")
    k2.metric("Backend Math Check", status)
    k3.metric("Anomaly Risk", f"{float(anomaly.get('risk_score', 0.0)):.2f}")
    k4.metric("Processing Time", f"{latency_s:.1f}s")

    if hash_exists_in_db(file_hash):
        st.warning("Duplicate detected: this exact file is already saved in SQLite (`invoices.db`).")

    if anomaly.get("is_anomaly"):
        st.warning(f"Flagged for review: {anomaly.get('reason', 'Unusual invoice values detected')}")

    math_bar_slot = st.empty()

    left_col, right_col = st.columns([1.0, 1.2], gap="large")

    with left_col:
        st.subheader("XAI Confidence Overlay")
        ocr_boxes = data.get("ocr_boxes", [])

        c1, c2, c3 = st.columns([2, 1, 1])
        with c1:
            min_conf = st.slider(
                "Min confidence filter",
                min_value=0.0,
                max_value=1.0,
                value=0.0,
                step=0.05,
            )
        with c2:
            show_labels = st.toggle("% Labels", value=False)
        with c3:
            show_overlay = st.toggle("Boxes", value=True)

        if ocr_boxes and show_overlay:
            annotated = draw_ocr_overlay(
                image, ocr_boxes, min_conf=min_conf, show_labels=show_labels
            )
            st.image(
                annotated,
                caption=f"{filename} · Green ≥ 90% · Amber 75–89% · Red < 75%",
                use_container_width=True,
            )
        else:
            st.image(image, caption=filename, use_container_width=True)

        b1, b2 = st.columns(2)
        with b1:
            if st.button("🔄 Re-run OCR", use_container_width=True):
                st.session_state["results_cache"].pop(file_key, None)
                st.rerun()
        with b2:
            st.download_button(
                "📥 Export JSON",
                data=json.dumps(data, indent=2),
                file_name=f"{Path(filename).stem}_extracted.json",
                mime="application/json",
                use_container_width=True,
            )

    with right_col:
        tab_edit, tab_items, tab_ocr, tab_json = st.tabs(
            ["✏️ Review & Edit", "📋 Line Items", "🔍 Raw OCR", "{ } Raw JSON"]
        )

        with tab_edit:
            vendor_name = st.text_input(
                "Vendor name", value=data.get("merchant_name") or "", key=f"t_vendor_{file_key}"
            )

            d1, d2 = st.columns(2)
            with d1:
                inv_date = st.text_input(
                    "Invoice date", value=data.get("invoice_date") or "", key=f"t_date_{file_key}"
                )
            with d2:
                payment_method = st.text_input(
                    "Payment method / Account",
                    value=data.get("payment_method") or "",
                    key=f"t_pay_{file_key}",
                )

            a1, a2 = st.columns([2, 1])
            with a1:
                total = st.number_input(
                    "Total amount",
                    value=float(data.get("total") or 0.0),
                    format="%.2f",
                    key=f"t_total_{file_key}",
                )
            with a2:
                currencies = ["USD", "IDR", "INR", "EUR", "GBP"]
                detected_curr = data.get("currency") or "USD"
                curr_idx = currencies.index(detected_curr) if detected_curr in currencies else 0
                currency = st.selectbox("Currency", currencies, index=curr_idx, key=f"t_curr_{file_key}")

            s1, s2, s3 = st.columns(3)
            with s1:
                subtotal = st.number_input(
                    "Subtotal",
                    value=float(data.get("subtotal") or 0.0),
                    format="%.2f",
                    key=f"t_sub_{file_key}",
                )
            with s2:
                tax = st.number_input(
                    "Tax",
                    value=float(data.get("tax") or 0.0),
                    format="%.2f",
                    key=f"t_tax_{file_key}",
                )
            with s3:
                discount = st.number_input(
                    "Discount",
                    value=float(data.get("discount") or 0.0),
                    format="%.2f",
                    key=f"t_disc_{file_key}",
                )

            is_balanced = abs((subtotal + tax - discount) - total) < 0.01

            if st.button("✅ Approve & Save to DB", type="primary", use_container_width=True):
                saved = save_invoice_to_db(
                    {
                        "File": filename,
                        "Vendor": vendor_name or "Unknown",
                        "Date": inv_date,
                        "Currency": currency,
                        "Subtotal": subtotal,
                        "Tax": tax,
                        "Discount": discount,
                        "Total": total,
                        "Payment Method": payment_method,
                        "OCR Confidence": f"{avg_conf * 100:.1f}%",
                        "Risk Score": round(float(anomaly.get("risk_score", 0.0)), 3),
                        "Status": "PASS" if is_balanced else "REVIEW",
                    },
                    file_hash=file_hash,
                )
                if saved:
                    st.success(f"Saved **{filename}** to SQLite (`{DB_PATH}`)!")
                    st.rerun()
                else:
                    st.info(f"**{filename}** is already saved in `{DB_PATH}` (skipped duplicate).")

        with tab_items:
            line_items = data.get("line_items") or []
            items_df = (
                pd.DataFrame(line_items)
                if line_items
                else pd.DataFrame(columns=["name", "quantity", "unit_price", "total_price"])
            )
            edited_items = st.data_editor(
                items_df,
                num_rows="dynamic",
                use_container_width=True,
                hide_index=True,
                key=f"editor_{file_key}",
            )
            if not edited_items.empty and "total_price" in edited_items.columns:
                items_sum = float(
                    pd.to_numeric(edited_items["total_price"], errors="coerce").fillna(0).sum()
                )
                st.caption(f"Sum of edited line items: **{items_sum:,.2f} {currency}**")
                if st.button("🔄 Sync Subtotal from Line Items", use_container_width=True):
                    st.session_state[f"t_sub_{file_key}"] = items_sum
                    st.rerun()

        with tab_ocr:
            if ocr_boxes:
                ocr_df = pd.DataFrame(
                    [
                        {
                            "Line": idx + 1,
                            "Text": b.get("text", ""),
                            "Confidence": round(float(b.get("confidence", 0.0)) * 100, 1),
                        }
                        for idx, b in enumerate(ocr_boxes)
                    ]
                )
                st.dataframe(ocr_df, use_container_width=True, hide_index=True)
            else:
                st.info("No OCR bounding box metadata returned.")

        with tab_json:
            st.json(data)

    with math_bar_slot.container():
        render_math_reconciliation_bar(
            subtotal=subtotal,
            tax=tax,
            discount=discount,
            actual_total=total,
            currency=currency,
        )


# ==========================================
# PAGE 2: BULK UPLOAD & QUEUE
# ==========================================
elif page == "2. Bulk Upload & Queue":
    st.title("Bulk Upload & Queue")
    st.caption(
        "Upload multiple invoices in any supported format (Images, PDF, etc.) with duplicate detection and automatic SQLite saving."
    )

    col_p1, col_p2 = st.columns(2)
    with col_p1:
        period_type = st.selectbox(
            "Batch period", ["Weekly", "Monthly", "Quarterly", "Full Year", "Custom"]
        )
    with col_p2:
        period_label = st.text_input("Label (optional)", value="2026 Batch")

    col_t1, col_t2, col_t3 = st.columns(3)
    with col_t1:
        auto_save = st.toggle("Auto-save to SQLite History", value=True)
    with col_t2:
        skip_non_docs = st.toggle("Skip .json files", value=True)
    with col_t3:
        skip_dupes = st.toggle("Skip duplicate files", value=True)

    bulk_files = st.file_uploader(
        "Upload invoices (multiple files)",
        type=None,
        accept_multiple_files=True,
        key="bulk_uploader_any",
    )

    if bulk_files:
        queued = [
            f
            for f in bulk_files
            if not (skip_non_docs and Path(f.name).suffix.lower() == ".json")
        ]
        skipped_count = len(bulk_files) - len(queued)
        msg = f"**{len(queued)}** file(s) queued for **{period_type} — {period_label}**."
        if skipped_count:
            msg += f" *(Skipped {skipped_count} `.json` file(s).)*"
        st.info(msg)

        run_col, clear_col = st.columns([2, 1])
        with run_col:
            start_bulk = st.button("🚀 Process & Extract All", type="primary", use_container_width=True)
        with clear_col:
            if st.button("🗑️ Clear Batch Results", use_container_width=True):
                st.session_state["bulk_results"] = []
                st.rerun()

        if start_bulk and queued:
            progress = st.progress(0, text="Starting extraction...")
            status_text = st.empty()
            live_table = st.empty()
            batch_rows = []

            for idx, f in enumerate(queued, start=1):
                file_bytes = f.getvalue()
                file_hash = compute_md5(file_bytes)
                file_key = f"{f.name}_{file_hash}"

                if skip_dupes and hash_exists_in_db(file_hash):
                    status_text.text(f"Skipping duplicate {idx}/{len(queued)}: {f.name}")
                    progress.progress(idx / len(queued), text=f"Processed {idx}/{len(queued)}")
                    continue

                status_text.text(f"Processing {idx}/{len(queued)}: {f.name}...")

                try:
                    if file_key in st.session_state["results_cache"]:
                        data = st.session_state["results_cache"][file_key]
                    else:
                        data = call_extract_api(
                            file_bytes,
                            f.name,
                            f.type or "application/octet-stream",
                        )
                        st.session_state["results_cache"][file_key] = data

                    avg_conf = float(data.get("avg_ocr_confidence", 0.0))
                    validation = data.get("validation", {}) or {}
                    anomaly = data.get("anomaly", {}) or {}
                    latency_s = float(data.get("processing_time_ms", 0.0)) / 1000.0

                    row = {
                        "Period": f"{period_type} ({period_label})",
                        "File": f.name,
                        "Vendor": data.get("merchant_name") or "Unknown",
                        "Date": data.get("invoice_date") or "",
                        "Currency": data.get("currency") or "USD",
                        "Subtotal": float(data.get("subtotal") or 0.0),
                        "Tax": float(data.get("tax") or 0.0),
                        "Discount": float(data.get("discount") or 0.0),
                        "Total": float(data.get("total") or 0.0),
                        "Payment Method": data.get("payment_method") or "",
                        "OCR Confidence": f"{avg_conf * 100:.1f}%",
                        "Risk Score": round(float(anomaly.get("risk_score", 0.0)), 3),
                        "Status": validation.get("status", "UNKNOWN"),
                        "Latency (s)": round(latency_s, 1),
                    }
                    batch_rows.append(row)
                    st.session_state["bulk_results"].append(row)

                    if auto_save:
                        save_invoice_to_db(row, file_hash=file_hash)

                except requests.RequestException as exc:
                    err_detail = (
                        exc.response.text
                        if getattr(exc, "response", None) is not None
                        else str(exc)
                    )
                    err_row = {
                        "Period": f"{period_type} ({period_label})",
                        "File": f.name,
                        "Vendor": "UNSUPPORTED / ERROR",
                        "Date": "",
                        "Currency": "",
                        "Subtotal": 0.0,
                        "Tax": 0.0,
                        "Discount": 0.0,
                        "Total": 0.0,
                        "Payment Method": "",
                        "OCR Confidence": "0.0%",
                        "Risk Score": 1.0,
                        "Status": f"FAILED: {err_detail}",
                        "Latency (s)": 0.0,
                    }
                    batch_rows.append(err_row)
                    st.session_state["bulk_results"].append(err_row)

                progress.progress(idx / len(queued), text=f"Processed {idx}/{len(queued)}")
                live_table.dataframe(pd.DataFrame(batch_rows), use_container_width=True, hide_index=True)

            status_text.success(f"Finished processing {len(queued)} file(s)!")

    if st.session_state["bulk_results"]:
        st.divider()
        st.subheader("Uploaded Batch Summary")
        tdf = pd.DataFrame(st.session_state["bulk_results"])

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Files Processed", len(tdf))
        m2.metric("Math Passed", int((tdf["Status"] == "PASS").sum()))
        m3.metric("Avg Latency", f"{tdf['Latency (s)'].mean():.1f}s")
        m4.metric("Total Spend (Raw Sum)", f"{tdf['Total'].sum():,.2f}")

        st.dataframe(tdf, use_container_width=True, hide_index=True)

        e1, e2, e3 = st.columns(3)
        with e1:
            st.download_button(
                "📥 Download CSV",
                data=tdf.to_csv(index=False).encode("utf-8"),
                file_name="uploaded_invoices_batch.csv",
                mime="text/csv",
                type="primary",
                use_container_width=True,
            )
        with e2:
            st.download_button(
                "📥 Download JSON",
                data=tdf.to_json(orient="records", indent=2).encode("utf-8"),
                file_name="uploaded_invoices_batch.json",
                mime="application/json",
                use_container_width=True,
            )
        with e3:
            try:
                xlsx_data = to_excel_bytes(tdf)
                st.download_button(
                    "📥 Download Excel (.xlsx)",
                    data=xlsx_data,
                    file_name="uploaded_invoices_batch.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    use_container_width=True,
                )
            except Exception:
                st.caption("Install `openpyxl` for Excel export.")


# ==========================================
# PAGE 3: APPROVED HISTORY & ANALYTICS
# ==========================================
else:
    st.title("Approved History & Analytics")
    records = approved_records

    if not records:
        st.info(
            "No invoices saved in SQLite yet. Approve one from **1. Review & Test Studio** or process a batch in **2. Bulk Upload & Queue**."
        )
        st.stop()

    df = pd.DataFrame(records)

    f1, f2, f3 = st.columns([2, 1, 1])
    with f1:
        search_q = st.text_input("Search vendor or filename", placeholder="e.g. Starbucks, receipt_001...")
    with f2:
        curr_filter = st.multiselect(
            "Currency", sorted(df["Currency"].dropna().unique().tolist())
        )
    with f3:
        status_filter = st.multiselect(
            "Status", sorted(df["Status"].dropna().unique().tolist())
        )

    filtered = df.copy()
    if search_q:
        mask = filtered["Vendor"].astype(str).str.contains(search_q, case=False, na=False) | filtered[
            "File"
        ].astype(str).str.contains(search_q, case=False, na=False)
        filtered = filtered[mask]
    if curr_filter:
        filtered = filtered[filtered["Currency"].isin(curr_filter)]
    if status_filter:
        filtered = filtered[filtered["Status"].isin(status_filter)]

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Saved Invoices", len(filtered))
    m2.metric("Unique Vendors", filtered["Vendor"].nunique())
    m3.metric("Total Spend (Raw Sum)", f"{filtered['Total'].sum():,.2f}")
    m4.metric("Avg Risk Score", f"{filtered['Risk Score'].mean():.3f}")

    c_left, c_right = st.columns(2)
    with c_left:
        st.subheader("Spend by Vendor")
        vendor_spend = (
            filtered.groupby("Vendor", as_index=True)["Total"]
            .sum()
            .sort_values(ascending=False)
            .head(10)
        )
        st.bar_chart(vendor_spend)

    with c_right:
        st.subheader("Invoices by Status")
        status_counts = filtered["Status"].value_counts()
        st.bar_chart(status_counts)

    st.subheader("Approved Ledger (SQLite)")
    display_df = filtered.drop(columns=["_hash"], errors="ignore")
    st.dataframe(display_df, use_container_width=True, hide_index=True)

    # Delete a single record by ID
    with st.expander("Manage Individual Records"):
        del_id = st.selectbox(
            "Select Invoice ID to remove",
            options=display_df["ID"].tolist(),
            format_func=lambda x: f"ID #{x} — {display_df.loc[display_df['ID'] == x, 'File'].values[0]}",
        )
        if st.button("Delete Selected Invoice", use_container_width=False):
            delete_invoice_from_db(int(del_id))
            st.success(f"Deleted invoice ID #{del_id}.")
            st.rerun()

    e1, e2, e3, e4 = st.columns(4)
    with e1:
        st.download_button(
            "📥 Export CSV",
            data=display_df.to_csv(index=False).encode("utf-8"),
            file_name="approved_invoices.csv",
            mime="text/csv",
            type="primary",
            use_container_width=True,
        )
    with e2:
        st.download_button(
            "📥 Export JSON",
            data=display_df.to_json(orient="records", indent=2).encode("utf-8"),
            file_name="approved_invoices.json",
            mime="application/json",
            use_container_width=True,
        )
    with e3:
        try:
            st.download_button(
                "📥 Export Excel",
                data=to_excel_bytes(display_df),
                file_name="approved_invoices.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
            )
        except Exception:
            st.caption("Install `openpyxl` for `.xlsx` export.")
    with e4:
        if st.button("🗑️ Clear SQLite DB", use_container_width=True):
            clear_invoices_db()
            st.rerun()