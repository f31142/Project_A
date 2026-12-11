import numpy as np
import pytest
from processing_bilateral import apply_bilateral_hu, roi_pair, roi_hu_stats


def test_shape_dtype_original_unchanged():
    a = np.arange(100, dtype=np.int16).reshape(10, 10) - 500
    before = a.copy()
    out = apply_bilateral_hu(a)
    assert out.shape == a.shape and out.dtype == np.float32
    np.testing.assert_array_equal(a, before)


def test_homogeneous_noise_reduction():
    a = np.random.default_rng(42).normal(60, 12, (64, 64)).astype(np.float32)
    b = apply_bilateral_hu(a, 30)
    assert b.std() < a.std() * 0.6
    assert abs(b.mean() - a.mean()) < 1


def test_edge_preservation():
    a = np.full((64, 64), 50, dtype=np.float32)
    a[:, 32:] = 150
    b = apply_bilateral_hu(a, 20)
    assert b[32, 32] - b[32, 31] > 95


def test_sigma_controls_smoothing():
    a = np.random.default_rng(42).normal(60, 12, (64, 64)).astype(np.float32)
    assert apply_bilateral_hu(a, 60).std() < apply_bilateral_hu(a, 2).std()


def test_hu_not_clipped_before_filter():
    a = np.full((32, 32), -700.5, dtype=np.float32)
    np.testing.assert_allclose(apply_bilateral_hu(a), a, atol=0.002)


@pytest.mark.parametrize('a,sigma', [(np.zeros((2,2,3)),30), (np.array([[np.nan]]),30), (np.ones((3,3)),0)])
def test_invalid_input(a, sigma):
    with pytest.raises(ValueError):
        apply_bilateral_hu(a, sigma)


def test_roi_coordinates_and_stats():
    a = np.arange(100).reshape(10,10)
    b = a + 10
    x, y = roi_pair(a, b, (2, 5, 3, 7))
    np.testing.assert_array_equal(x, a[3:7, 2:5])
    assert x.shape == y.shape == (4,3)
    s = roi_hu_stats(a, b, (2, 5, 3, 7))
    assert s['mean_after'] - s['mean_before'] == 10
    assert s['std_before'] == s['std_after']


def test_invalid_roi():
    with pytest.raises(ValueError):
        roi_pair(np.zeros((3,3)), np.zeros((3,3)), (0,4,0,3))


@pytest.mark.parametrize('photometric', ['MONOCHROME1', 'MONOCHROME2'])
def test_dicom_pipeline(tmp_path, photometric):
    pytest.importorskip('pydicom')
    pytest.importorskip('dicom_ct')
    from pydicom.dataset import FileDataset, FileMetaDataset
    from pydicom.uid import ExplicitVRLittleEndian, CTImageStorage, generate_uid
    from dicom_ct import read_ct_hu, ct_hu_display_image, render_ct_png
    from processing_bilateral import process_dicom_bilateral
    from PIL import Image
    from io import BytesIO
    path = tmp_path / 'slice.dcm'
    meta = FileMetaDataset()
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    meta.MediaStorageSOPClassUID = CTImageStorage
    meta.MediaStorageSOPInstanceUID = generate_uid()
    ds = FileDataset(str(path), {}, file_meta=meta, preamble=b'\0'*128)
    ds.SOPClassUID = CTImageStorage
    ds.SOPInstanceUID = meta.MediaStorageSOPInstanceUID
    ds.Modality = 'CT'
    ds.Rows = ds.Columns = 32
    ds.SamplesPerPixel = 1
    ds.PhotometricInterpretation = photometric
    ds.BitsAllocated = ds.BitsStored = 16
    ds.HighBit = 15
    ds.PixelRepresentation = 0
    ds.RescaleSlope = 2
    ds.RescaleIntercept = -1024
    ds.RescaleType = 'HU'
    pixels = np.arange(1024, dtype='<u2').reshape(32,32)
    ds.PixelData = pixels.tobytes()
    ds.save_as(path, enforce_file_format=True)
    saved = path.read_bytes()
    hu, photo = read_ct_hu(path, require_hu=True)
    np.testing.assert_array_equal(hu, pixels.astype(float)*2-1024)
    expected = ((np.clip(hu,-125,225)+125)/350*255).astype(np.uint8)
    if photometric == 'MONOCHROME1':
        expected = 255-expected
    np.testing.assert_array_equal(np.asarray(Image.open(BytesIO(render_ct_png(path)))), expected)
    result = process_dicom_bilateral(path, 30)
    assert result.display_rgb.shape == (32,32,3)
    np.testing.assert_array_equal(result.display_rgb, np.asarray(ct_hu_display_image(result.filtered_hu, photo).convert('RGB')))
    assert path.read_bytes() == saved
