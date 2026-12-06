from unittest.mock import Mock

import numpy as np
import pytest

from ai_segmentation import DEFAULT_CHECKPOINT, load_litemedsam, predict_slice_mask


@pytest.fixture
def torch_runtime():
    pytest.importorskip("cv2")
    return pytest.importorskip("torch")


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
    if not DEFAULT_CHECKPOINT.is_file():
        pytest.skip("로컬 LiteMedSAM 가중치가 필요합니다.")
    pytest.importorskip("segment_anything")
    pytest.importorskip("timm")
    y, x = np.ogrid[:97, :161]
    disc = (x - 111) ** 2 + (y - 50) ** 2 < 19 ** 2
    gray = np.where(disc, 180, 45).astype(np.uint8)

    mask = predict_slice_mask(load_litemedsam(), gray, (88, 135, 28, 73))

    assert mask.shape == gray.shape and mask.dtype == np.bool_
    assert mask[disc].any() and not mask.all()
