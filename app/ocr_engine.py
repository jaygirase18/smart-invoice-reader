import os
import tempfile
from typing import Dict, List, Tuple, Union

os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
os.environ["FLAGS_enable_pir_api"] = "0"

from paddleocr import PaddleOCR

_ocr_instance = None


def get_ocr_engine() -> PaddleOCR:
    global _ocr_instance
    if _ocr_instance is None:
        _ocr_instance = PaddleOCR(
            use_textline_orientation=True,
            lang="en",
            enable_mkldnn=False,
        )
    return _ocr_instance


def run_ocr(image_input: Union[str, bytes]) -> Tuple[List[Dict], float]:
    """
    Run PaddleOCR on an image (file path or raw bytes) and return:
      - tokens: list of {text, confidence, box}
      - avg_confidence: average confidence score across all detected lines
    """
    ocr = get_ocr_engine()
    temp_path = None

    try:
        if isinstance(image_input, (bytes, bytearray)):
            with tempfile.NamedTemporaryFile(delete=False, suffix=".png") as tmp:
                tmp.write(image_input)
                temp_path = tmp.name
            target = temp_path
        else:
            target = image_input

        results = ocr.predict(target)

        tokens = []
        scores = []

        for res in results:
            texts = res.get("rec_texts", [])
            rec_scores = res.get("rec_scores", [])
            polys = res.get("rec_polys", [])

            for i, text in enumerate(texts):
                score = float(rec_scores[i]) if i < len(rec_scores) else 0.0
                box = polys[i].tolist() if i < len(polys) else []
                tokens.append({
                    "text": text,
                    "confidence": round(score, 4),
                    "box": box,
                })
                scores.append(score)

        avg_conf = round(sum(scores) / len(scores), 4) if scores else 0.0
        return tokens, avg_conf

    finally:
        if temp_path and os.path.exists(temp_path):
            os.remove(temp_path)