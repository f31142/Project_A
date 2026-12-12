"""Optional SEG registration: validate, inspect and resolve server-side paths."""
from pathlib import Path, PurePosixPath

SEG_RELATIVE_PATH = "seg/seg.dcm"


def validate_seg_upload(file):
    if file is None:
        return []
    if Path(file.name).suffix.lower() != ".dcm":
        return ["SEG 파일은 .dcm 형식이어야 해요."]
    if not file.getvalue():
        return ["SEG 파일의 내용이 비어 있어요."]
    return []


def inspect_ct_and_seg(folder):
    """Use the same CT and tumor-mask validators as the viewer."""
    from dicom_ct import load_ct_series, validate_ct_pixels
    from dicom_seg import load_tumor_masks

    slices = load_ct_series(folder)
    validate_ct_pixels(slices)
    load_tumor_masks(folder / SEG_RELATIVE_PATH, slices)
    return slices[0].series_instance_uid, len(slices)


def resolve_seg_path(storage, image_ref, seg_ref, app_dir):
    """New refs are relative to storage.root; allow the earlier test_seg convention.

    Reject arbitrary paths and references to another upload. The viewer also
    revalidates CT/SEG geometry before using the mask.
    """
    if not isinstance(seg_ref, str) or not isinstance(image_ref, str):
        raise ValueError("SEG 저장 경로가 올바르지 않아요.")
    if seg_ref == f"{image_ref}/{SEG_RELATIVE_PATH}":
        path = storage.path_for(seg_ref)
        folder = storage.path_for(image_ref)
        if folder not in path.parents:
            raise ValueError("SEG가 현재 업로드 폴더 밖에 있어요.")
        return path
    # Compatibility with the previously suggested manual assets/test_seg path.
    parts = PurePosixPath(seg_ref).parts
    if len(parts) == 3 and parts[:2] == ("assets", "test_seg") and parts[2].lower().endswith(".dcm"):
        base = (Path(app_dir) / "assets" / "test_seg").resolve()
        path = (base / parts[2]).resolve()
        if path.parent == base:
            return path
    raise ValueError("SEG 저장 경로가 올바르지 않아요.")
