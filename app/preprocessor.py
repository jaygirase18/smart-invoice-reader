import cv2
import numpy as np


def preprocess_image(image_path: str) -> str:
    """
    Preprocess an invoice/receipt image for better OCR accuracy.
    Applies denoising and local contrast enhancement (CLAHE),
    then saves a temporary processed copy and returns its path.
    """
    img = cv2.imread(image_path)
    if img is None:
        return image_path

    # Convert to grayscale
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    # Light denoising while preserving text edges
    denoised = cv2.fastNlMeansDenoising(gray, h=10, templateWindowSize=7, searchWindowSize=21)

    # Contrast Limited Adaptive Histogram Equalization (great for uneven lighting/shadows)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(denoised)

    # Convert back to 3-channel BGR (PaddleOCR expects 3 channels)
    output = cv2.cvtColor(enhanced, cv2.COLOR_GRAY2BGR)

    processed_path = image_path.rsplit(".", 1)[0] + "_preprocessed.png"
    cv2.imwrite(processed_path, output)
    return processed_path