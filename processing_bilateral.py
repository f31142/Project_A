"""Single-slice bilateral filtering in Hounsfield units (educational use)."""
from dataclasses import dataclass

import cv2
import numpy as np

DIAMETER = 9
SIGMA_SPACE = 5.0


def apply_bilateral_hu(hu, sigma_hu=30.0, d=DIAMETER, sigma_space=SIGMA_SPACE):
    """Filter physical intensity values before windowing; never mutate the input."""
    src = np.ascontiguousarray(hu, dtype=np.float32)
    if src.ndim != 2 or not src.size or not np.isfinite(src).all():
        raise ValueError("A finite, nonempty 2D HU array is required.")
    if not np.isfinite(sigma_hu) or sigma_hu <= 0:
        raise ValueError("sigma_hu must be positive and finite.")
    if not isinstance(d, int) or d < 1 or d % 2 == 0:
        raise ValueError("d must be a positive odd integer.")
    if not np.isfinite(sigma_space) or sigma_space <= 0:
        raise ValueError("sigma_space must be positive and finite.")
    return cv2.bilateralFilter(src, d, float(sigma_hu), float(sigma_space),
                               borderType=cv2.BORDER_REFLECT_101)


@dataclass(frozen=True)
class BilateralResult:
    original_hu: np.ndarray
    filtered_hu: np.ndarray
    display_rgb: np.ndarray


def process_dicom_bilateral(path, sigma_hu=30.0):
    # Imported here so the numeric algorithm can also be tested independently.
    from dicom_ct import read_ct_hu, ct_hu_display_image

    hu, photometric = read_ct_hu(path, require_hu=True)
    filtered = apply_bilateral_hu(hu, sigma_hu)
    rgb = np.asarray(ct_hu_display_image(filtered, photometric).convert("RGB"))
    return BilateralResult(hu, filtered, rgb)


def roi_pair(original, filtered, bounds):
    """Crop identical half-open coordinates: x0, x1, y0, y1."""
    a, b = np.asarray(original), np.asarray(filtered)
    if a.shape != b.shape or a.ndim not in (2, 3):
        raise ValueError("ROI input shapes must match.")
    x0, x1, y0, y1 = bounds
    height, width = a.shape[:2]
    if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
        raise ValueError("Invalid ROI bounds.")
    return a[y0:y1, x0:x1], b[y0:y1, x0:x1]


def roi_hu_stats(original, filtered, bounds):
    a, b = roi_pair(original, filtered, bounds)
    return {"mean_before": float(np.mean(a, dtype=np.float64)),
            "mean_after": float(np.mean(b, dtype=np.float64)),
            "std_before": float(np.std(a, dtype=np.float64)),
            "std_after": float(np.std(b, dtype=np.float64))}
