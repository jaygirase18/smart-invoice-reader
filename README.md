# Smart Invoice Reader

An end-to-end invoice and receipt OCR extraction pipeline with a FastAPI/API backend, Streamlit UI, SQLite persistence, folder watcher support, and CORD dataset evaluation scripts.

## Repository Structure

```text
smart-invoice-reader/
├── app/
│   ├── api.py              # API endpoints for invoice/receipt processing
│   ├── database.py         # SQLite persistence layer
│   ├── extractor.py        # Field & line-item extraction logic
│   ├── ocr_engine.py       # OCR pipeline integration (PaddleOCR / PaddleX)
│   ├── preprocessor.py     # Image cleanup & orientation/dewarp helpers
│   ├── schemas.py          # Data models & validation schemas
│   ├── validator.py        # Math & consistency checks
│   ├── anomaly.py          # Anomaly detection rules
│   ├── visualizer.py       # Bounding-box / extraction overlays
│   ├── watcher.py          # Incoming/processed/failed folder watcher
│   ├── README.md           # Module-level notes
│   └── tests/
│       └── test_validator.py
├── eval/
│   ├── __init__.py
│   └── benchmark.py        # Benchmark runner
├── download_cord.py        # CORD dataset download helper
├── evaluate.py             # Evaluation script
├── step2_load_data.py      # Pipeline walkthrough: data loading
├── step3_run_ocr.py        # Pipeline walkthrough: OCR execution
├── step4_parse_receipt.py  # Pipeline walkthrough: receipt parsing
├── step5_app.py            # Pipeline walkthrough: app prototype
├── streamlit_app.py        # Interactive Streamlit interface
└── .gitignore
```

## Setup (Windows / PowerShell)

1. Create and activate a virtual environment:
   ```powershell
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   ```
2. Install dependencies (Python 3.11 recommended):
   ```powershell
   pip install -r requirements.txt
   ```
   *(If you haven't generated a root `requirements.txt` yet, install your FastAPI, Streamlit, database, and PaddleOCR/PaddleX packages, then run `pip freeze > requirements.txt`.)*

## Running the App

* **Streamlit UI:**
  ```powershell
  streamlit run streamlit_app.py
  ```
* **Evaluation & Benchmarking:**
  ```powershell
  python download_cord.py
  python evaluate.py
  python -m eval.benchmark
  ```
* **Unit Tests:**
  ```powershell
  pytest app/tests/test_validator.py
  ```

## Ignored Local Artifacts

Runtime and dataset artifacts are excluded via `.gitignore` so the repository stays clean:
* Virtual environments (`venv/`, `.venv/`)
* Local databases and JSON outputs (`invoices.db`, `*.db`, `parsed_receipt.json`)
* Queue folders (`incoming_invoices/`, `processed_invoices/`, `failed_invoices/`)
* Local datasets/samples (`cord_100/`, `sample_receipt.png`)