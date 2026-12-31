import os
import shutil
import time
from pathlib import Path
import requests

API_URL = "http://127.0.0.1:8000/v1/extract"
WATCH_DIR = Path("incoming_invoices")
PROCESSED_DIR = Path("processed_invoices")
FAILED_DIR = Path("failed_invoices")
SUPPORTED_EXTS = {".jpg", ".jpeg", ".png", ".pdf", ".webp", ".bmp", ".tiff"}
POLL_SECONDS = 3


def ensure_dirs() -> None:
    WATCH_DIR.mkdir(exist_ok=True)
    PROCESSED_DIR.mkdir(exist_ok=True)
    FAILED_DIR.mkdir(exist_ok=True)


def process_file(file_path: Path) -> None:
    print(f"[WATCHER] Found: {file_path.name} -> sending to API...")
    try:
        with open(file_path, "rb") as f:
            resp = requests.post(
                API_URL,
                files={"file": (file_path.name, f)},
                timeout=180,
            )

        if resp.status_code == 200:
            data = resp.json()
            print(
                f"[OK] #{data.get('invoice_id')} | "
                f"Merchant: {data.get('merchant_name')} | "
                f"Total: {data.get('currency')} {data.get('total')} | "
                f"Status: {data.get('status')} | "
                f"Duplicate: {data.get('is_duplicate')}"
            )
            dest = PROCESSED_DIR / file_path.name
            shutil.move(str(file_path), str(dest))
        else:
            print(f"[ERROR] {file_path.name}: HTTP {resp.status_code} - {resp.text[:200]}")
            shutil.move(str(file_path), str(FAILED_DIR / file_path.name))

    except Exception as exc:
        print(f"[FAILED] {file_path.name}: {exc}")
        if file_path.exists():
            shutil.move(str(file_path), str(FAILED_DIR / file_path.name))


def main() -> None:
    ensure_dirs()
    print(f"[WATCHER] Monitoring '{WATCH_DIR.resolve()}' every {POLL_SECONDS}s...")
    print("[WATCHER] Drop a .jpg, .png, or .pdf into incoming_invoices/ (Ctrl+C to stop).")

    try:
        while True:
            for item in sorted(WATCH_DIR.iterdir()):
                if item.is_file() and item.suffix.lower() in SUPPORTED_EXTS:
                    process_file(item)
            time.sleep(POLL_SECONDS)
    except KeyboardInterrupt:
        print("\n[WATCHER] Stopped.")


if __name__ == "__main__":
    main()