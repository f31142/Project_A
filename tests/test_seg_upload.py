from pathlib import Path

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


def test_real_dicom_registration_and_analysis(tmp_path):
    pytest.importorskip("pydicom")
    from ct_analysis import build_analysis_slices, measure_tumor
    from dicom_ct import load_ct_series
    from dicom_seg import load_tumor_masks

    demo = Path(__file__).resolve().parents[1] / "assets/synthetic_ct/HCC_001"
    ct = [Upload(p.name, p.read_bytes()) for p in sorted((demo / "ct").glob("*.dcm"))]
    seg = Upload("seg.dcm", (demo / "seg.dcm").read_bytes())
    repo, storage = InMemoryCaseRepository(), LocalFileStorage(tmp_path)
    saved = register_case(repo, storage, "TEST_D_001", "CT", ct, seg_file=seg)
    record = case_record("TEST_D_001", repo.get("TEST_D_001"))
    path = resolve_seg_path(storage, record["storage_ref"], record["seg_storage_ref"], tmp_path)
    slices = load_ct_series(storage.path_for(saved["image_ref"]), expected_series_uid=saved["series_uid"])
    masks = load_tumor_masks(path, slices)
    measurement = measure_tumor(build_analysis_slices(slices, masks))
    assert len(slices) == 48
    assert measurement.volume_ml == pytest.approx(41.8932, abs=0.0001)


def test_real_dicom_wrong_reference_rejected(tmp_path):
    pytest.importorskip("pydicom")
    from io import BytesIO
    from pydicom import dcmread
    from pydicom.uid import generate_uid

    demo = Path(__file__).resolve().parents[1] / "assets/synthetic_ct/HCC_001"
    ct = [Upload(p.name, p.read_bytes()) for p in sorted((demo / "ct").glob("*.dcm"))]
    ds = dcmread(demo / "seg.dcm")
    for series in ds.ReferencedSeriesSequence:
        series.SeriesInstanceUID = generate_uid()
    out = BytesIO()
    ds.save_as(out, enforce_file_format=True)
    repo, storage = InMemoryCaseRepository(), LocalFileStorage(tmp_path)
    with pytest.raises(CaseStoreError, match="등록을 취소"):
        register_case(repo, storage, "TEST_D_001", "CT", ct, seg_file=Upload("seg.dcm", out.getvalue()))
    assert repo.get("TEST_D_001") is None
    assert not list((storage.root / "cases/TEST_D_001").iterdir())
