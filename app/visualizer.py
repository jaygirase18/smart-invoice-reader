import cv2
import numpy as np
from PIL import Image

def draw_ocr_boxes(image: Image.Image, ocr_items: list[dict]) -> Image.Image:
    """
    Draw color-coded bounding boxes + confidence scores on the receipt.
    Green >= 0.90 | Yellow >= 0.70 | Red < 0.70
    """
    img = cv2.cvtColor(np.array(image.convert("RGB")), cv2.COLOR_RGB2BGR)

    for item in ocr_items:
        bbox = item.get("bbox")
        conf = float(item.get("confidence", 0.0))
        if not bbox or len(bbox) != 4:
            continue

        pts = np.array(bbox, dtype=np.int32).reshape((-1, 1, 2))
        if conf >= 0.90:
            color = (34, 197, 94)     # Green (high confidence)
        elif conf >= 0.70:
            color = (234, 179, 8)     # Yellow (medium)
        else:
            color = (239, 68, 68)     # Red (low)

        cv2.polylines(img, [pts], isClosed=True, color=color, thickness=2)

        x, y = int(bbox[0][0]), max(int(bbox[0][1]) - 6, 12)
        cv2.putText(
            img,
            f"{conf:.2f}",
            (x, y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            color,
            1,
            cv2.LINE_AA,
        )

    return Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))