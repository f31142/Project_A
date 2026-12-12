"""CT의 표시 영상에서 Canny 경계와 SEG 윤곽을 같은 ROI로 비교합니다."""

import cv2
import numpy as np

from roi_analysis import normalize_roi_bounds

CANNY_COLOR = (79, 195, 247)  # 하늘색
SEG_COLOR = (255, 215, 0)  # 노란색
OVERLAP_COLOR = (206, 148, 255)  # 보라색


def compare_canny_roi(
    image: np.ndarray,
    bounds: tuple[int, int, int, int] | None,
    low_threshold: int = 50,
    high_threshold: int = 150,
    *,
    tumor_mask: np.ndarray | None = None,
    show_canny: bool = True,
    show_seg: bool = True,
) -> tuple[tuple[int, int, int, int], np.ndarray, np.ndarray] | None:
    """원본 좌표의 ROI, 원본 ROI, 색상 윤곽을 그린 ROI를 반환합니다.

    경계는 전체 단면에서 먼저 계산하고 ROI를 잘라냅니다. 따라서 ROI의
    사각형 경계가 영상이나 종양의 경계로 잘못 표시되는 것을 피할 수 있습니다.
    """
    image = np.asarray(image)
    if image.ndim != 3 or image.shape[2] != 3 or image.dtype != np.uint8 or not image.size:
        raise ValueError("8비트 RGB 표시 영상이 필요해요.")
    if not 0 <= low_threshold <= high_threshold <= 255:
        raise ValueError("경계 임계값은 0~255의 오름차순이어야 해요.")

    height, width = image.shape[:2]
    bounds = normalize_roi_bounds(bounds, width, height)
    if bounds is None:
        return None

    x0, x1, y0, y1 = bounds
    original_roi = image[y0:y1, x0:x1].copy()
    result = original_roi.copy()
    canny_roi = None

    if show_canny:
        gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
        blurred = cv2.GaussianBlur(gray, (5, 5), sigmaX=1.0)
        edges = cv2.Canny(blurred, low_threshold, high_threshold, L2gradient=True)
        canny_roi = edges[y0:y1, x0:x1] != 0
        result[canny_roi] = CANNY_COLOR

    if show_seg and tumor_mask is not None:
        mask = np.asarray(tumor_mask, dtype=bool)
        if mask.shape != (height, width):
            raise ValueError("CT와 SEG 단면의 크기가 일치해야 해요.")
        interior = cv2.erode(
            mask.astype(np.uint8), np.ones((3, 3), dtype=np.uint8),
            borderType=cv2.BORDER_CONSTANT, borderValue=0,
        ).astype(bool)
        outline = mask & ~interior
        seg_roi = outline[y0:y1, x0:x1]
        result[seg_roi] = SEG_COLOR
        if canny_roi is not None:
            result[canny_roi & seg_roi] = OVERLAP_COLOR

    return bounds, original_roi, result
