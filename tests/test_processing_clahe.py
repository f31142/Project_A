import numpy as np
import pytest

from processing_clahe import apply_clahe, apply_clahe_rgb


def _low_contrast(height=96, width=128, seed=0):
    """밝기 90~130 사이에 몰린 흐릿한 영상 + 약한 잡음."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:height, 0:width]
    base = 110 + 12 * np.sin(xx / 11) + 8 * np.cos(yy / 7) + rng.normal(0, 2, (height, width))
    return np.clip(base, 0, 255).astype(np.uint8)


def test_keeps_shape_and_dtype():
    image = _low_contrast()
    result = apply_clahe(image, 2.0, 8)
    assert result.shape == image.shape
    assert result.dtype == np.uint8


@pytest.mark.parametrize("shape", [(79, 120), (300, 417), (5, 7), (512, 512)])
def test_handles_sizes_not_divisible_by_tiles(shape):
    image = _low_contrast(*shape)
    assert apply_clahe(image, 2.0, 16).shape == shape


def test_increases_contrast_of_flat_image():
    image = _low_contrast()
    assert apply_clahe(image, 2.0, 8).std() > image.std() * 1.5


def test_higher_clip_limit_gives_stronger_contrast():
    image = _low_contrast()
    weak = apply_clahe(image, 1.0, 8).std()
    strong = apply_clahe(image, 5.0, 8).std()
    assert strong > weak


def test_uniform_image_stays_uniform():
    image = np.full((64, 64), 120, dtype=np.uint8)
    result = apply_clahe(image, 2.0, 8)
    assert np.unique(result).size == 1


def test_preserves_brightness_order_within_a_tile():
    # 한 구역 안에서는 밝은 픽셀이 더 어두워지지 않습니다.
    image = np.tile(np.arange(100, 164, dtype=np.uint8), (64, 1))
    result = apply_clahe(image, 2.0, 1)
    assert np.all(np.diff(result[0].astype(int)) >= 0)


def test_rgb_returns_three_equal_channels():
    gray = _low_contrast()
    rgb = np.repeat(gray[..., None], 3, axis=2)
    result = apply_clahe_rgb(rgb, 2.0, 8)
    assert result.shape == rgb.shape
    assert result.dtype == np.uint8
    assert np.array_equal(result[..., 0], result[..., 1])
    assert np.array_equal(result[..., 0], apply_clahe(gray, 2.0, 8))


def test_rejects_non_uint8_gray():
    with pytest.raises(ValueError):
        apply_clahe(np.zeros((8, 8), dtype=np.float32))


def test_matches_opencv_when_available():
    cv2 = pytest.importorskip("cv2")
    for shape in [(96, 128), (79, 120)]:
        image = _low_contrast(*shape, seed=3)
        for clip in (1.0, 2.0, 5.0):
            for tiles in (4, 8, 16):
                expected = cv2.createCLAHE(clipLimit=clip, tileGridSize=(tiles, tiles)).apply(image)
                diff = np.abs(expected.astype(int) - apply_clahe(image, clip, tiles).astype(int))
                assert diff.max() <= 1
