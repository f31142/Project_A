import numpy as np
import pytest

from connected_components import measure_connected_components


def test_two_rectangles_match_their_labels_and_physical_areas():
    mask = np.zeros((8, 12), dtype=bool)
    mask[0:2, 1:4] = True  # 2 × 3 = 6픽셀
    mask[4:7, 7:11] = True  # 3 × 4 = 12픽셀
    mask.setflags(write=False)  # SEG 로더가 넘기는 형식

    labels, regions = measure_connected_components(mask, pixel_spacing_mm=(0.5, 0.8))

    assert labels.shape == mask.shape
    np.testing.assert_array_equal(labels > 0, mask)
    assert len(regions) == 2
    by_label = {region.label: region for region in regions}
    small = by_label[labels[0, 1]]
    large = by_label[labels[4, 7]]
    assert small.label != large.label
    assert (small.pixel_count, large.pixel_count) == (6, 12)
    assert small.area_mm2 == pytest.approx(2.4)
    assert large.area_mm2 == pytest.approx(4.8)


def test_diagonal_pixels_form_one_region_and_hole_stays_background():
    mask = np.array([
        [255, 255, 255,   0],
        [255,   0, 255,   0],
        [255, 255, 255,   0],
        [  0,   0,   0, 255],
    ], dtype=np.uint8)
    labels, regions = measure_connected_components(mask, (1.0, 1.0))

    assert len(regions) == 1
    assert labels[0, 0] == labels[3, 3] == regions[0].label
    assert labels[1, 1] == 0
    assert regions[0].pixel_count == 9
    assert regions[0].area_mm2 == 9.0


def test_background_only_has_no_regions():
    labels, regions = measure_connected_components(np.zeros((3, 5), dtype=bool))
    assert labels.shape == (3, 5)
    assert not labels.any()
    assert regions == []


@pytest.mark.parametrize("spacing", [None, (0.0, 1.0), (1.0, np.nan), (0.5,)])
def test_pixel_count_is_available_without_usable_spacing(spacing):
    _, regions = measure_connected_components(np.array([[0, 1]], dtype=np.uint8), spacing)
    assert regions[0].pixel_count == 1
    assert regions[0].area_mm2 is None


@pytest.mark.parametrize("mask", [np.zeros((2, 3, 4)), np.empty((0, 3)), np.array([[0, 2, 3]])])
def test_rejects_non_slice_or_non_binary_input(mask):
    with pytest.raises(ValueError, match="마스크"):
        measure_connected_components(mask)
