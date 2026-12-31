import os
os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
os.environ["FLAGS_enable_pir_api"] = "0"

from paddleocr import PaddleOCR

print("Loading PaddleOCR...")
ocr = PaddleOCR(
    use_textline_orientation=True,
    lang="en",
    enable_mkldnn=False,
)

print("Running OCR on sample_receipt.png...")
results = ocr.predict("sample_receipt.png")

print("\n--- Extracted Text ---")
for res in results:
    texts = res.get("rec_texts", [])
    scores = res.get("rec_scores", [])
    for text, score in zip(texts, scores):
        print(f"[{score:.2f}] {text}")