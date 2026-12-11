import numpy as np
import pytest

from processing_canny import CANNY_COLOR, OVERLAP_COLOR, SEG_COLOR, compare_canny_roi


@pytest.fixture
def ct_and_seg():
    image = np.full((48, 64, 3), 20, dtype=np.uint8)
    image[8:39, 12:51] = 200
    mask = np.zeros(image.shape[:2], dtype=bool)
    mask[8:39, 12:51] = True
    return image, mask


def colored_pixels(image, color):
    return np.all(image == color, axis=2)


def test_compares_both_contours_without_changing_source(ct_and_seg):
    image, mask = ct_and_seg
    before_image, before_mask = image.copy(), mask.copy()
    bounds, original, result = compare_canny_roi(image, (4, 60, 2, 45), tumor_mask=mask)

    assert bounds == (4, 60, 2, 45)
    np.testing.assert_array_equal(original, image[2:45, 4:60])
    assert result.shape == original.shape and result.dtype == np.uint8
    colored = np.zeros(result.shape[:2], dtype=bool)
    for color in (CANNY_COLOR, SEG_COLOR, OVERLAP_COLOR):
        pixels = colored_pixels(result, color)
        assert pixels.any()
        colored |= pixels
    np.testing.assert_array_equal(result[~colored], original[~colored])
    np.testing.assert_array_equal(image, before_image)
    np.testing.assert_array_equal(mask, before_mask)


@pytest.mark.parametrize(("show_canny", "show_seg", "expected"), [
    (True, False, {CANNY_COLOR}),
    (False, True, {SEG_COLOR}),
    (False, False, set()),
])
def test_independent_contour_switches(ct_and_seg, show_canny, show_seg, expected):
    image, mask = ct_and_seg
    _, original, result = compare_canny_roi(
        image, (0, 64, 0, 48), tumor_mask=mask, show_canny=show_canny, show_seg=show_seg,
    )
    actual = {color for color in (CANNY_COLOR, SEG_COLOR, OVERLAP_COLOR)
              if colored_pixels(result, color).any()}
    assert actual == expected
    if not expected:
        np.testing.assert_array_equal(result, original)


def test_roi_crop_does_not_create_false_boundaries(ct_and_seg):
    image, mask = ct_and_seg
    # The selection is wholly inside the solid region and its CT intensity is uniform.
    _, original, result = compare_canny_roi(image, (20, 40, 15, 30), tumor_mask=mask)
    np.testing.assert_array_equal(result, original)


def test_roi_bounds_are_clipped_and_keep_xy_coordinates(ct_and_seg):
    image, mask = ct_and_seg
    normalized, original, _ = compare_canny_roi(image, (100, 42, 25, -3), tumor_mask=mask)
    assert normalized == (42, 64, 0, 25)
    np.testing.assert_array_equal(original, image[0:25, 42:64])


@pytest.mark.parametrize("bounds", [None, (4, 4, 1, 4), (100, 101, 2, 3)])
def test_missing_or_empty_roi(ct_and_seg, bounds):
    image, _ = ct_and_seg
    assert compare_canny_roi(image, bounds) is None


def test_canny_works_without_seg_and_uses_thresholds():
    image = np.full((32, 32, 3), 80, dtype=np.uint8)
    image[:, 16:] = 116
    _, _, low = compare_canny_roi(image, (0, 32, 0, 32), 5, 20)
    _, original, high = compare_canny_roi(image, (0, 32, 0, 32), 180, 255)
    assert colored_pixels(low, CANNY_COLOR).any()
    assert not colored_pixels(low, SEG_COLOR).any()
    np.testing.assert_array_equal(high, original)


def test_rejects_invalid_processing_inputs(ct_and_seg):
    image, _ = ct_and_seg
    with pytest.raises(ValueError, match="임계값"):
        compare_canny_roi(image, (0, 64, 0, 48), 200, 20)
    with pytest.raises(ValueError, match="크기"):
        compare_canny_roi(image, (0, 64, 0, 48), tumor_mask=np.ones((5, 5)))
    with pytest.raises(ValueError, match="8비트"):
        compare_canny_roi(image.astype(float), (0, 64, 0, 48))
