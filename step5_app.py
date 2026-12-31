import json
import os
import tempfile
import pandas as pd
import streamlit as st

os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
os.environ["FLAGS_enable_pir_api"] = "0"

from paddleocr import PaddleOCR
from step4_parse_receipt import extract_receipt_fields

st.set_page_config(page_title="Smart Invoice Reader", page_icon="🧾", layout="wide")

st.title("Smart Invoice & Receipt Reader")
st.write("Upload a receipt or invoice image to extract structured fields, run automated math validation, and export JSON/CSV.")

@st.cache_resource
def load_ocr_model():
    return PaddleOCR(use_textline_orientation=True, lang="en", enable_mkldnn=False)

uploaded_file = st.file_uploader("Upload an invoice or receipt (PNG, JPG, JPEG)", type=["png", "jpg", "jpeg"])

if uploaded_file is not None:
    col1, col2 = st.columns(2)

    with col1:
        st.subheader("Uploaded Document")
        st.image(uploaded_file, use_container_width=True)

    with col2:
        st.subheader("Extracted Data")
        with st.spinner("Running PaddleOCR and validating fields..."):
            # Save uploaded file temporarily for PaddleOCR
            suffix = os.path.splitext(uploaded_file.name)[1]
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                tmp.write(uploaded_file.getbuffer())
                tmp_path = tmp.name

            try:
                ocr = load_ocr_model()
                results = ocr.predict(tmp_path)

                lines = []
                rows = []
                for res in results:
                    texts = res.get("rec_texts", [])
                    scores = res.get("rec_scores", [])
                    lines.extend(texts)
                    for t, s in zip(texts, scores):
                        rows.append({"text": t, "confidence": round(float(s), 3)})

                structured = extract_receipt_fields(lines)
            finally:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)

        # Summary metrics
        m1, m2, m3 = st.columns(3)
        m1.metric("Subtotal", structured["subtotal"] if structured["subtotal"] is not None else "N/A")
        m2.metric("Tax", structured["tax"] if structured["tax"] is not None else "N/A")
        m3.metric("Total", structured["total"] if structured["total"] is not None else "N/A")

        status = structured["math_validation"].get("status", "UNKNOWN")
        if status.startswith("PASS"):
            st.success(f"Math Validation: {status}")
        else:
            st.warning(f"Math Validation: {status}")

        if structured.get("payment_method"):
            st.info(f"Payment Method: {structured['payment_method']}")

        

        # Download buttons
        json_str = json.dumps(structured, indent=2)
        st.download_button(
            label="Download JSON",
            data=json_str,
            file_name="parsed_invoice.json",
            mime="application/json",
        )

        df = pd.DataFrame(rows)
        st.download_button(
            label="Download OCR Lines (CSV)",
            data=df.to_csv(index=False),
            file_name="ocr_lines.csv",
            mime="text/csv",
        )

        with st.expander("View Raw OCR Lines & Confidence"):
            st.dataframe(df, use_container_width=True)