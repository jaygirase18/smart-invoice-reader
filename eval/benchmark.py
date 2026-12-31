import glob
import os
import time

from app.anomaly import detector
from app.extractor import extract_invoice_fields
from app.ocr_engine import run_ocr
from app.preprocessor import preprocess_image
from app.validator import validate_invoice


def run_benchmark(image_dir: str = "."):
    patterns = ["*.png", "*.jpg", "*.jpeg"]
    images = []
    for p in patterns:
        images.extend(glob.glob(os.path.join(image_dir, p)))

    # Skip temporary preprocessed copies
    images = [img for img in images if "_preprocessed" not in img]

    if not images:
        print(f"No images found in {image_dir}")
        return

    latencies = []
    confidences = []
    math_passes = 0
    anomalies = 0

    print(f"Benchmarking {len(images)} invoice image(s)...\n")

    for img_path in images:
        start = time.perf_counter()
        proc_path = preprocess_image(img_path)
        tokens, avg_conf = run_ocr(proc_path)
        fields = extract_invoice_fields(tokens)
        val = validate_invoice(
            subtotal=fields["subtotal"],
            tax=fields["tax"],
            discount=fields["discount"],
            total=fields["total"],
            line_items=fields["line_items"],
            avg_ocr_confidence=avg_conf,
        )
        anom = detector.score(fields["total"], fields["tax"], fields["discount"])
        elapsed = (time.perf_counter() - start) * 1000

        if proc_path != img_path and os.path.exists(proc_path):
            os.remove(proc_path)

        latencies.append(elapsed)
        confidences.append(avg_conf)
        if val.math_passed:
            math_passes += 1
        if anom.is_anomaly:
            anomalies += 1

        print(
            f"- {os.path.basename(img_path)} | "
            f"{elapsed:.0f} ms | "
            f"conf={avg_conf:.2f} | "
            f"status={val.status} | "
            f"anomaly={anom.is_anomaly}"
        )

    n = len(images)
    print("\n--- Benchmark Summary ---")
    print(f"Images evaluated   : {n}")
    print(f"Avg latency        : {sum(latencies) / n:.0f} ms")
    print(f"Avg OCR confidence : {sum(confidences) / n:.2f}")
    print(f"Math pass rate     : {math_passes / n:.1%}")
    print(f"Anomaly rate       : {anomalies / n:.1%}")


if __name__ == "__main__":
    run_benchmark(".")