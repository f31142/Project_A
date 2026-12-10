"""CLAHE 대비 보정 (Contrast Limited Adaptive Histogram Equalization).

CT 단면을 가로·세로 ``tile_size``개 구역으로 나누고, 구역마다 히스토그램
평활화로 밝기 차이를 키웁니다. 히스토그램의 각 칸은 ``clip_limit`` 배까지만
허용하고 넘친 만큼은 모든 칸에 고르게 나눠, 잡음이 지나치게 강조되지 않게
합니다. 구역 경계가 보이지 않도록 이웃한 네 구역의 결과를 거리에 따라 섞습니다.

OpenCV의 ``cv2.createCLAHE(clipLimit, tileGridSize)``와 같은 방식이며,
서버 용량을 아끼려고 OpenCV 없이 NumPy만으로 구현했습니다.
"""

from __future__ import annotations

import numpy as np

BINS = 256


def _tile_luts(padded: np.ndarray, grid: int, clip_limit: float) -> np.ndarray:
    """구역마다 0~255 → 0~255 변환표를 만듭니다. 결과 모양은 (grid, grid, 256)."""
    tile_h, tile_w = padded.shape[0] // grid, padded.shape[1] // grid
    area = tile_h * tile_w

    tiles = padded.reshape(grid, tile_h, grid, tile_w).transpose(0, 2, 1, 3)
    offsets = (np.arange(grid * grid) * BINS).reshape(grid, grid, 1, 1)
    hist = np.bincount((tiles.astype(np.int64) + offsets).ravel(), minlength=grid * grid * BINS)
    hist = hist.reshape(grid, grid, BINS)

    if clip_limit > 0:
        limit = max(int(clip_limit * area / BINS), 1)
        excess = np.maximum(hist - limit, 0).sum(axis=-1, keepdims=True)
        hist = np.minimum(hist, limit)
        # 넘친 개수를 모든 칸에 똑같이 나누고, 남는 몇 개는 일정 간격으로 한 개씩 더합니다.
        batch, residual = excess // BINS, excess % BINS
        hist = hist + batch
        step = np.maximum(BINS // np.maximum(residual, 1), 1)
        index = np.arange(BINS)
        hist = hist + ((index % step == 0) & (index // step < residual))

    cdf = np.cumsum(hist, axis=-1)
    return np.clip(np.rint(cdf * ((BINS - 1) / area)), 0, BINS - 1).astype(np.uint8)


def _centre_weights(length: int, tile: int, grid: int):
    """각 픽셀이 섞을 두 구역 번호와 뒤쪽 구역의 비율."""
    position = np.arange(length, dtype=np.float32) / tile - 0.5
    first = np.floor(position)
    weight = (position - first).astype(np.float32)
    first = first.astype(np.intp)
    return np.clip(first, 0, grid - 1), np.clip(first + 1, 0, grid - 1), weight


def apply_clahe(gray: np.ndarray, clip_limit: float = 2.0, tile_size: int = 8) -> np.ndarray:
    """8비트 흑백 영상에 CLAHE를 적용합니다.

    clip_limit: 대비 제한값. 클수록 대비가 강해지고 잡음도 두드러집니다. 0이면 제한 없음.
    tile_size: 가로·세로 구역 수. 클수록 더 좁은 범위의 밝기 차이를 살립니다.
    """
    gray = np.asarray(gray)
    if gray.ndim != 2 or gray.dtype != np.uint8:
        raise ValueError("CLAHE는 2차원 uint8 흑백 영상만 받습니다.")
    height, width = gray.shape
    grid = int(max(1, min(int(tile_size), height, width)))

    # 구역 수로 나눠떨어지지 않으면 가장자리를 거울처럼 덧붙입니다.
    # OpenCV와 같은 결과가 나오도록 한쪽만 안 나눠떨어져도 양쪽 모두 덧붙입니다.
    if height % grid or width % grid:
        pad_h, pad_w = grid - height % grid, grid - width % grid
        padded = np.pad(gray, ((0, pad_h), (0, pad_w)), mode="reflect")
    else:
        padded = gray
    luts = _tile_luts(padded, grid, float(clip_limit))

    tile_h, tile_w = padded.shape[0] // grid, padded.shape[1] // grid
    y0, y1, wy = _centre_weights(height, tile_h, grid)
    x0, x1, wx = _centre_weights(width, tile_w, grid)
    y0, y1, wy = y0[:, None], y1[:, None], wy[:, None]

    top = luts[y0, x0, gray] * (1 - wx) + luts[y0, x1, gray] * wx
    bottom = luts[y1, x0, gray] * (1 - wx) + luts[y1, x1, gray] * wx
    return np.clip(np.rint(top * (1 - wy) + bottom * wy), 0, 255).astype(np.uint8)


def apply_clahe_rgb(image: np.ndarray, clip_limit: float = 2.0, tile_size: int = 8) -> np.ndarray:
    """화면에 띄운 CT 단면(RGB)에 CLAHE를 적용해 같은 모양의 RGB로 돌려줍니다."""
    image = np.asarray(image)
    if image.ndim == 2:
        gray = image
    elif image.ndim == 3 and image.shape[2] >= 3:
        rgb = image[..., :3].astype(np.float32)
        gray = np.rint(rgb @ np.array([0.299, 0.587, 0.114], dtype=np.float32))
    else:
        raise ValueError("RGB 또는 흑백 영상만 받습니다.")
    result = apply_clahe(np.clip(gray, 0, 255).astype(np.uint8), clip_limit, tile_size)
    return np.repeat(result[..., None], 3, axis=2)
