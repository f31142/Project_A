from io import BytesIO

import pytest

import case_store
from case_list import case_record
from case_store import (
    CaseAlreadyExistsError, CaseStoreError, CaseWriteRejectedError,
    InMemoryCaseRepository, LocalFileStorage, register_case,
)
from seg_upload import resolve_seg_path


class Upload:
    def __init__(self, name, data):
        self.name, self.data = name, data

    def getvalue(self):
        return self.data


@pytest.fixture
def files():
    return [Upload("a.dcm", b"ct")], Upload("seg.dcm", b"seg")


@pytest.fixture
def stores(tmp_path):
    return InMemoryCaseRepository(), LocalFileStorage(tmp_path)


@pytest.fixture
def inspector(monkeypatch):
    def check(folder):
        assert (folder / "0001.dcm").read_bytes() == b"ct"
        assert (folder / "seg/seg.dcm").read_bytes() == b"seg"
        assert len(list(folder.glob("*.dcm"))) == 1
        return "1.2.3", 1
    monkeypatch.setattr(case_store, "inspect_ct_and_seg", check)


def test_optional_seg_registered_and_resolved(stores, files, inspector):
    repo, storage = stores
    ct, seg = files
    saved = register_case(repo, storage, "TEST_D_001", "치료 전 CT", ct,
                          created_by="registrar", assignee_uid="reviewer", seg_file=seg)
    doc = repo.get("TEST_D_001")
    assert doc["seg_ref"] == saved["image_ref"] + "/seg/seg.dcm"
    assert doc["series_uid"] == "1.2.3"
    assert doc["file_count"] == doc["slice_count"] == 1
    assert doc["total_bytes"] == 2 and doc["seg_bytes"] == 3
    assert doc["assignee_uid"] == "reviewer" and doc["created_by"] == "registrar"
    record = case_record("TEST_D_001", doc)
    path = resolve_seg_path(storage, record["storage_ref"], record["seg_storage_ref"], storage.root)
    assert path.read_bytes() == b"seg"


def test_ct_only_keeps_old_schema(stores, files):
    repo, storage = stores
    saved = register_case(repo, storage, "TEST_D_001", "CT", files[0],
                          inspect_series=lambda folder: ("1.2.3", 1))
    assert "seg_ref" not in saved and "seg_bytes" not in saved
    assert not (storage.path_for(saved["image_ref"]) / "seg").exists()


@pytest.mark.parametrize("name,data", [("bad.txt", b"x"), ("empty.dcm", b"")])
def test_bad_seg_input(stores, files, name, data):
    repo, storage = stores
    with pytest.raises(CaseStoreError):
        register_case(repo, storage, "TEST_D_001", "CT", files[0], seg_file=Upload(name, data))
    assert not (storage.root / "cases").exists()


def test_mismatch_cleans_both(stores, files, monkeypatch):
    repo, storage = stores
    def mismatch(folder):
        raise ValueError("SEG references another CT")
    monkeypatch.setattr(case_store, "inspect_ct_and_seg", mismatch)
    with pytest.raises(CaseStoreError, match="등록을 취소"):
        register_case(repo, storage, "TEST_D_001", "CT", files[0], seg_file=files[1])
    assert repo.get("TEST_D_001") is None
    assert not list((storage.root / "cases/TEST_D_001").iterdir())


@pytest.mark.parametrize("error,kept", [(CaseWriteRejectedError("denied"), False), (TimeoutError(), True)])
def test_write_failure_cleanup_policy(stores, files, inspector, monkeypatch, error, kept):
    repo, storage = stores
    def fail(*args):
        raise error
    monkeypatch.setattr(repo, "create", fail)
    with pytest.raises(CaseStoreError):
        register_case(repo, storage, "TEST_D_001", "CT", files[0], seg_file=files[1])
    paths = list((storage.root / "cases/TEST_D_001").iterdir())
    assert bool(paths) == kept
    if kept:
        assert (paths[0] / "seg/seg.dcm").is_file()


def test_duplicate_preserves_old_files(stores, files, inspector):
    repo, storage = stores
    saved = register_case(repo, storage, "TEST_D_001", "CT", files[0], seg_file=files[1])
    with pytest.raises(CaseAlreadyExistsError):
        register_case(repo, storage, "TEST_D_001", "CT", files[0], seg_file=files[1])
    assert len(list((storage.root / "cases/TEST_D_001").iterdir())) == 1
    assert storage.path_for(saved["seg_ref"]).read_bytes() == b"seg"


@pytest.mark.parametrize("ref", ["../seg.dcm", "/etc/seg.dcm", "cases/OTHER/a/seg/seg.dcm"])
def test_rejects_arbitrary_seg_paths(stores, ref):
    _, storage = stores
    with pytest.raises(ValueError):
        resolve_seg_path(storage, "cases/TEST_D_001/a", ref, storage.root)


def test_legacy_test_seg_path(stores):
    _, storage = stores
    assert resolve_seg_path(storage, "cases/TEST_D_001/a", "assets/test_seg/TEST_D_001.dcm", storage.root) == storage.root / "assets/test_seg/TEST_D_001.dcm"


@pytest.fixture
def generated_dicom_files(tmp_path):
    """별도 자료 없이 CT 3장과 이에 대응하는 실제 BINARY SEG 파일을 만듭니다."""
    pytest.importorskip("pydicom")
    import numpy as np
    from pydicom import dcmread
    from pydicom.uid import generate_uid
    from dicom_ct import load_ct_series
    from test_case_series import ct_bytes
    from test_dicom_seg import DicomSegTests

    directory = tmp_path / "source_ct"
    directory.mkdir()
    uid = generate_uid()
    for index, position in enumerate((0.0, 2.5, 5.0), 1):
        ds = dcmread(BytesIO(ct_bytes(position, uid)))
        ds.Rows = ds.Columns = 8
        ds.PixelSpacing = [1.0, 2.0]
        ds.PixelData = np.zeros((8, 8), dtype="<i2").tobytes()
        ds.save_as(directory / f"{index}.dcm", enforce_file_format=True)

    slices = load_ct_series(directory)
    generator = DicomSegTests()
    generator.path = tmp_path / "source_seg.dcm"
    generator.slices = slices
    generator.shape = (8, 8)
    generator.series_uid = uid
    generator.grid_uid = slices[0].frame_of_reference_uid
    first = np.zeros(generator.shape, dtype=bool)
    last = first.copy()
    first.flat[:32] = True
    last.flat[:24] = True
    seg = generator.make_seg([(7, slices[2], last), (7, slices[0], first)])
    output = BytesIO()
    seg.save_as(output, enforce_file_format=True)
    ct = [Upload(p.name, p.read_bytes()) for p in sorted(directory.glob("*.dcm"))]
    return ct, Upload("seg.dcm", output.getvalue())


def test_generated_dicom_registration_and_analysis(tmp_path, generated_dicom_files):
    from ct_analysis import build_analysis_slices, measure_tumor
    from dicom_ct import load_ct_series
    from dicom_seg import load_tumor_masks

    ct, seg = generated_dicom_files
    repo, storage = InMemoryCaseRepository(), LocalFileStorage(tmp_path)
    saved = register_case(repo, storage, "TEST_D_001", "CT", ct, seg_file=seg)
    record = case_record("TEST_D_001", repo.get("TEST_D_001"))
    path = resolve_seg_path(storage, record["storage_ref"], record["seg_storage_ref"], tmp_path)
    slices = load_ct_series(storage.path_for(saved["image_ref"]), expected_series_uid=saved["series_uid"])
    masks = load_tumor_masks(path, slices)
    measurement = measure_tumor(build_analysis_slices(slices, masks))
    assert len(slices) == 3
    assert measurement.areas_mm2 == {1: 64.0, 3: 48.0}
    assert measurement.volume_ml == pytest.approx(0.28)


def test_generated_dicom_wrong_reference_rejected(tmp_path, generated_dicom_files):
    from pydicom import dcmread
    from pydicom.uid import generate_uid

    ct, seg = generated_dicom_files
    ds = dcmread(BytesIO(seg.getvalue()))
    for series in ds.ReferencedSeriesSequence:
        series.SeriesInstanceUID = generate_uid()
    out = BytesIO()
    ds.save_as(out, enforce_file_format=True)
    repo, storage = InMemoryCaseRepository(), LocalFileStorage(tmp_path)
    with pytest.raises(CaseStoreError, match="등록을 취소"):
        register_case(repo, storage, "TEST_D_001", "CT", ct, seg_file=Upload("seg.dcm", out.getvalue()))
    assert repo.get("TEST_D_001") is None
    assert not list((storage.root / "cases/TEST_D_001").iterdir())


@pytest.mark.parametrize("damage", ["missing", "truncated", "different_frame"])
def test_ct_damage_is_rejected_even_with_valid_seg(tmp_path, generated_dicom_files, damage):
    from pydicom import dcmread
    from pydicom.uid import generate_uid

    ct, seg = generated_dicom_files
    # 종양 마스크가 없는 가운데 단면까지 모두 검사해야 합니다.
    ds = dcmread(BytesIO(ct[1].getvalue()))
    if damage == "missing":
        del ds.PixelData
    elif damage == "truncated":
        ds.PixelData = b"\x00\x00"
    else:
        ds.FrameOfReferenceUID = generate_uid()
    out = BytesIO()
    ds.save_as(out, enforce_file_format=True)
    ct[1] = Upload("damaged.dcm", out.getvalue())
    repo, storage = InMemoryCaseRepository(), LocalFileStorage(tmp_path / "uploads")
    expected = "환자 좌표계 UID" if damage == "different_frame" else "CT 픽셀 데이터를 읽을 수 없어요"
    with pytest.raises(CaseStoreError, match=expected):
        register_case(repo, storage, "TEST_D_001", "CT", ct, seg_file=seg)
    assert repo.get("TEST_D_001") is None
    assert not list((storage.root / "cases/TEST_D_001").iterdir())
