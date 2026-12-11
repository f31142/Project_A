from unittest.mock import Mock

import numpy as np
import pytest

from ai_segmentation import DEFAULT_CHECKPOINT, configured_checkpoint, load_litemedsam, predict_slice_mask


@pytest.fixture
def torch_runtime():
    pytest.importorskip("cv2")
    return pytest.importorskip("torch")


def test_checkpoint_configuration_is_independent_of_working_directory(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("LITEMEDSAM_CHECKPOINT", raising=False)
    assert configured_checkpoint() == DEFAULT_CHECKPOINT
    monkeypatch.setenv("LITEMEDSAM_CHECKPOINT", "models/lite_medsam.pth")
    assert configured_checkpoint() == DEFAULT_CHECKPOINT
    missing = tmp_path / "missing.pth"
    monkeypatch.setenv("LITEMEDSAM_CHECKPOINT", str(missing))
    assert configured_checkpoint() == missing
    with pytest.raises(FileNotFoundError) as error:
        load_litemedsam()
    assert str(missing) in str(error.value)


@pytest.mark.parametrize(("shape", "bounds", "resized_shape", "expected_box"), [
    ((201, 400), (325, 75, -8, 67), (129, 256), [48, 0, 208, 43]),
    ((400, 201), (67, 250, 325, 75), (256, 129), [43, 48, 129, 208]),
])
def test_viewer_box_matches_resized_slice(torch_runtime, shape, bounds, resized_shape, expected_box):
    gray = np.full(shape, 20, dtype=np.uint8)
    gray[shape[0] // 2:] = 150
    expected_mask = gray == 150
    model = Mock(device="cpu")
    model.image_encoder.img_size = 256
    model.return_value = [{"masks": torch_runtime.from_numpy(expected_mask)[None, None]}]

    mask = predict_slice_mask(model, gray, bounds)

    sample = model.call_args.args[0][0]
    assert model.call_args.kwargs == {"multimask_output": False}
    assert sample["original_size"] == shape
    np.testing.assert_allclose(sample["boxes"].numpy(), [expected_box])
    image = sample["image"].numpy()
    assert image.shape == (3, *resized_shape)
    assert image.min() == 0 and image.max() == 1
    np.testing.assert_array_equal(image[0], image[2])
    np.testing.assert_array_equal(mask, expected_mask)


@pytest.mark.parametrize("bounds", [None, (1, 1, 0, 8), (-10, -2, 0, 8), (0, 8, np.nan, 5)])
def test_rejects_invalid_roi_before_inference(bounds):
    with pytest.raises(ValueError, match="ROI"):
        predict_slice_mask(None, np.zeros((8, 12), dtype=np.uint8), bounds)


@pytest.mark.parametrize("gray", [np.empty((0, 12), np.uint8), np.zeros((8, 12), np.int16)])
def test_requires_nonempty_display_pixels(gray):
    with pytest.raises(ValueError, match="흑백 픽셀"):
        predict_slice_mask(None, gray, (0, 5, 0, 5))


def test_official_weights_return_mask_without_seg(torch_runtime):
    if not configured_checkpoint().is_file():
        pytest.skip("로컬 LiteMedSAM 가중치가 필요합니다.")
    pytest.importorskip("segment_anything")
    pytest.importorskip("timm")
    y, x = np.ogrid[:97, :161]
    disc = (x - 111) ** 2 + (y - 50) ** 2 < 19 ** 2
    gray = np.where(disc, 180, 45).astype(np.uint8)

    mask = predict_slice_mask(load_litemedsam(), gray, (88, 135, 28, 73))

    assert mask.shape == gray.shape and mask.dtype == np.bool_
    assert mask[disc].any() and not mask.all()


@pytest.mark.parametrize(("spacing", "expected_area"), [
    ((0.5, 2.0), 0.03), (None, None), ((0.0, 2.0), None), ((np.nan, 2.0), None),
])
def test_mask_area_counts_only_foreground_pixels(spacing, expected_area):
    from ai_segmentation import measure_mask_area

    mask = np.array([[True, False, False], [True, False, True]])
    assert measure_mask_area(mask, spacing) == (3, expected_area)


def test_reference_selects_whole_region_even_beyond_the_prompt():
    pytest.importorskip("cv2")
    from ai_segmentation import reference_region_for_roi

    first = np.zeros((10, 12), dtype=bool)
    first[1:4, 1:4] = True
    first[4, 4] = True  # 대각선으로 붙은 픽셀도 같은 영역입니다.
    other = np.zeros_like(first)
    other[6:9, 8:11] = True
    combined = first | other
    np.testing.assert_array_equal(reference_region_for_roi(combined, (2, 4, 2, 4)), first)
    assert reference_region_for_roi(combined, (0, 12, 0, 10)) is None
    assert reference_region_for_roi(combined, (5, 7, 2, 4)) is None
    np.testing.assert_array_equal(combined, first | other)


def test_dice_counts_mask_pixels_and_checks_the_grid():
    from ai_segmentation import dice_score

    ai = np.array([[1, 1, 0], [0, 0, 0]], dtype=bool)
    ref = np.array([[0, 1, 1], [0, 0, 0]], dtype=bool)
    empty = np.zeros_like(ai)
    assert dice_score(ai, ref) == 0.5
    assert dice_score(ai, ai) == 1
    assert dice_score(ai, ~ai) == 0
    assert dice_score(empty, ref) == 0
    assert dice_score(empty, empty) is None
    with pytest.raises(ValueError):
        dice_score(ai, ref[:1])
