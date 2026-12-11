from colorsys import hsv_to_rgb
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(frozen=True)
class ComponentArea:
    label: int
    pixel_count: int
    area_mm2: float | None


def component_color(label: int) -> tuple[int, int, int]:
    """단면의 영역 번호를 CT 오버레이와 범례가 공유하는 RGB 색으로 바꿉니다."""
    palette = ((45, 212, 191), (255, 174, 76), (126, 177, 255), (236, 138, 195))
    if 1 <= label <= len(palette):
        return palette[label - 1]
    # 영역이 많아도 처음 네 색을 반복하지 않도록 색상환을 나누어 씁니다.
    hue = (label * 0.61803398875) % 1.0
    return tuple(round(255 * channel) for channel in hsv_to_rgb(hue, 0.55, 0.98))


def overlay_components(original: np.ndarray, labels: np.ndarray) -> np.ndarray:
    """같은 격자의 RGB CT에 영역 내부는 반투명하게, 테두리는 원색으로 표시합니다."""
    if original.shape != (*labels.shape, 3) or labels.ndim != 2:
        raise ValueError("CT와 SEG 단면의 가로·세로 크기가 일치해야 해요.")
    colors = [(0, 0, 0)] + [component_color(i) for i in range(1, int(labels.max()) + 1)]
    color_map = np.asarray(colors, dtype=np.uint8)[labels]
    foreground = labels > 0
    interior = cv2.erode(foreground.astype(np.uint8), np.ones((3, 3), np.uint8),
                         borderType=cv2.BORDER_CONSTANT, borderValue=0).astype(bool)
    overlay = original.copy()
    blended = cv2.addWeighted(original, 0.45, color_map, 0.55, 0)
    overlay[interior] = blended[interior]
    border = foreground & ~interior
    overlay[border] = color_map[border]
    return overlay


def measure_connected_components(
    mask: np.ndarray, pixel_spacing_mm: tuple[float, float] | None = None,
) -> tuple[np.ndarray, list[ComponentArea]]:
    """SEG 한 단면을 8방향으로 구분해 픽셀별 영역 번호와 영역별 면적을 반환합니다.

    배경 번호는 0입니다. 행·열 간격을 확인할 수 없으면 area_mm2는 None입니다.
    """
    mask = np.asarray(mask)
    if mask.ndim != 2 or mask.size == 0:
        raise ValueError("가로와 세로 크기가 있는 SEG 단면 마스크가 필요해요.")
    if mask.dtype != np.bool_ and not (
        np.isin(mask, (0, 1)).all() or np.isin(mask, (0, 255)).all()
    ):
        raise ValueError("SEG 마스크는 이진값(0/1 또는 0/255)이어야 해요.")

    binary_mask = np.ascontiguousarray(mask, dtype=np.uint8)
    label_count, labels, stats, _ = cv2.connectedComponentsWithStats(binary_mask, connectivity=8)

    pixel_area_mm2 = None
    if pixel_spacing_mm is not None:
        spacing = np.asarray(pixel_spacing_mm, dtype=float)
        if spacing.shape == (2,) and np.isfinite(spacing).all() and (spacing > 0).all():
            row_mm, col_mm = spacing
            pixel_area_mm2 = float(row_mm * col_mm)

    regions = []
    for label in range(1, label_count):
        pixel_count = int(stats[label, cv2.CC_STAT_AREA])
        area_mm2 = pixel_count * pixel_area_mm2 if pixel_area_mm2 is not None else None
        regions.append(ComponentArea(label, pixel_count, area_mm2))
    return labels, regions
