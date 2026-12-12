"""실제 app.py에서 ROI 변경, 단면 이동 및 이력 저장까지 검증합니다."""

from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import streamlit as st
from PIL import Image
from pydicom import dcmread
from pydicom.uid import generate_uid
from streamlit.testing.v1 import AppTest

import auth_ui
import case_ui
import processing_canny_ui
import processing_ui
import report_ui
import review_ui
import test_dicom_seg
import workflow_ui
from case_list import case_record
from case_store import LocalFileStorage
from dicom_ct import load_ct_series
from processing_canny import CANNY_COLOR, OVERLAP_COLOR, SEG_COLOR
from processing_store import ProcessingRepository
from report_store import ReportRepository
from review_store import ReviewRepository
from test_case_series import Upload, ct_bytes
from test_workflow_store import DB, R, run
from workflow_store import IN_PROGRESS, WorkflowRepository


@pytest.fixture
def viewer(monkeypatch, tmp_path):
    uid = generate_uid()
    shape = (48, 64)
    files = []
    for number in range(2):
        ds = dcmread(BytesIO(ct_bytes(number * 2.5, uid)))
        pixels = np.full(shape, -80, dtype="<i2")
        pixels[8:39, 12:51] = 180
        ds.Rows, ds.Columns = shape
        ds.RescaleIntercept = 0
        ds.PixelData = pixels.tobytes()
        buffer = BytesIO()
        ds.save_as(buffer, enforce_file_format=True)
        files.append(Upload(f"{number}.dcm", buffer.getvalue()))

    storage = LocalFileStorage(tmp_path / "uploads")
    upload = storage.save_upload("C1", files)
    slices = load_ct_series(storage.path_for(upload), expected_series_uid=uid)
    seg_path = storage.path_for(upload) / "seg" / "seg.dcm"
    seg_path.parent.mkdir()
    # Reuse the existing DICOM SEG generator; only the first slice has a mask.
    seg_fixture = test_dicom_seg.DicomSegTests()
    seg_fixture.path, seg_fixture.shape, seg_fixture.slices = seg_path, shape, slices
    seg_fixture.series_uid = uid
    seg_fixture.grid_uid = slices[0].frame_of_reference_uid
    mask = np.zeros(shape, dtype=bool)
    mask[8:39, 12:51] = True
    seg_fixture.make_seg([(7, slices[0], mask)]).save_as(seg_path, enforce_file_format=True)

    db = DB()
    db.docs[("cases", "C1")].update(
        image_ref=upload, seg_ref=f"{upload}/seg/seg.dcm", series_uid=uid,
        slice_count=2, storage_backend="jcloud_disk", assignee_uid=R.uid,
        review_status=IN_PROGRESS, exam_type="치료 전 CT",
    )
    workflow = WorkflowRepository(db, "server-time", run)
    repository = ProcessingRepository(workflow, storage)
    # AppTest has no frontend for the existing viewport/dock JavaScript components.
    monkeypatch.setattr(st.components.v2, "component", lambda *args, **kwargs: lambda **_: None)
    # Its ButtonGroup serializer also treats single-selection controls as lists.
    # Radio widgets preserve the same keys and single-choice values during this test.
    monkeypatch.setattr(st, "segmented_control", st.radio)
    monkeypatch.setattr(auth_ui, "require_login", lambda: R)
    monkeypatch.setattr(auth_ui, "require_permission", lambda permission: R)
    monkeypatch.setattr(workflow_ui, "repository", lambda: workflow)
    monkeypatch.setattr(processing_ui, "repository", lambda: repository)
    monkeypatch.setattr(report_ui, "repository", lambda: ReportRepository(workflow))
    monkeypatch.setattr(review_ui, "_repository", lambda: ReviewRepository(db, "server-time", workflow))
    monkeypatch.setattr(case_ui, "load_cases", lambda _: {
        "C1": case_ui._with_server_path(case_record("C1", db.docs[("cases", "C1")]), storage),
    })

    previews = []
    render = processing_canny_ui.render_comparison

    def record_preview(*args, **kwargs):
        preview = render(*args, **kwargs)
        previews.append(preview)
        return preview

    monkeypatch.setattr(processing_canny_ui, "render_comparison", record_preview)
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=30)
    app.session_state["viewer_case_id"] = "C1"
    app.session_state["compare_processing_C1"] = True
    app.session_state["processing_method_algorithm_C1"] = "Canny 경계 검출"
    app.session_state["roi_mode_C1"] = "좌표 슬라이더"
    return app, previews, repository, slices


def contains_color(result, color):
    return np.all(result == color, axis=2).any()


def test_canny_uses_latest_roi_and_persists_the_previews(viewer):
    app, previews, repository, slices = viewer
    app.run()
    assert not app.exception
    assert app.button(key="d_processing_save_C1").disabled
    assert previews[-1][1] is None

    app.toggle(key="show_roi_C1").set_value(True).run()
    assert not app.exception
    roi_key = f"C1_{slices[0].series_instance_uid}_{slices[0].sop_instance_uid}"
    app.slider(key=f"roi_x_{roi_key}").set_value((4, 60)).run()
    app.slider(key=f"roi_y_{roi_key}").set_value((2, 45)).run()
    original, result, params = previews[-1]
    assert not app.exception and result.shape == (43, 56, 3)
    assert (params["roi_x0"], params["roi_x1"], params["roi_y0"], params["roi_y1"]) == (4, 60, 2, 45)
    assert all(contains_color(result, color) for color in (CANNY_COLOR, SEG_COLOR, OVERLAP_COLOR))
    measurements = [m.value for m in app.metric if m.label in ("최대 종양 면적", "전체 종양 부피")]
    assert measurements

    app.toggle(key="b_canny_edges_C1").set_value(False).run()
    _, result, params = previews[-1]
    assert not contains_color(result, CANNY_COLOR) and contains_color(result, SEG_COLOR)
    assert not params["show_canny"]
    app.toggle(key="b_canny_seg_C1").set_value(False).run()
    original, result, params = previews[-1]
    with Image.open(BytesIO(original)) as image:
        np.testing.assert_array_equal(result, np.asarray(image))
    app.toggle(key="b_canny_edges_C1").set_value(True).run()
    _, result, params = previews[-1]
    assert contains_color(result, CANNY_COLOR) and not contains_color(result, SEG_COLOR)
    assert not params["show_seg"]
    app.toggle(key="b_canny_seg_C1").set_value(True).run()
    app.slider(key="b_canny_threshold_C1").set_value((35, 120)).run()

    app.button(key="d_processing_save_C1").click().run()
    assert not app.exception and not app.error
    original, result, params = previews[-1]
    record = repository.history(R, "C1")[0]
    assert record["algorithm"] == "canny" and record["slice_number"] == 1
    assert record["parameters"] == params
    original_saved, result_saved = repository.images(R, "C1", record["record_id"])
    assert original_saved == original
    with Image.open(BytesIO(result_saved)) as image:
        np.testing.assert_array_equal(np.asarray(image), result)
    assert app.selectbox(key="d_processing_history_C1").value == record["record_id"]
    assert [m.value for m in app.metric if m.label in ("최대 종양 면적", "전체 종양 부피")] == measurements


def test_changes_slice_without_reusing_another_slices_roi(viewer):
    app, previews, _, slices = viewer
    app.session_state["show_roi_C1"] = True
    app.run()
    assert not app.exception
    first_roi_key = f"C1_{slices[0].series_instance_uid}_{slices[0].sop_instance_uid}"
    app.slider(key=f"roi_x_{first_roi_key}").set_value((4, 60)).run()
    first_parameters = previews[-1][2]

    app.toggle(key="show_roi_C1").set_value(False).run()
    app.slider(key="slice_C1").set_value(2).run()
    assert not app.exception
    assert previews[-1][1] is None
    assert app.toggle(key="b_canny_seg_C1").disabled
    assert app.button(key="d_processing_save_C1").disabled

    app.toggle(key="show_roi_C1").set_value(True).run()
    _, result, parameters = previews[-1]
    assert not app.exception and not parameters["show_seg"]
    assert result is not None
    assert not contains_color(result, SEG_COLOR)

    app.slider(key="slice_C1").set_value(1).run()
    assert not app.exception
    assert previews[-1][2] == first_parameters
    assert not app.toggle(key="b_canny_seg_C1").disabled


def test_drag_selection_updates_comparison_in_the_same_rerun(viewer, monkeypatch):
    app, previews, _, slices = viewer
    roi_selection = {"x": [4.2, 59.1], "y": [2.2, 44.3]}
    chart = st.altair_chart

    def chart_with_drag_event(*args, **kwargs):
        if str(kwargs.get("key", "")).startswith("roi_drag_"):
            return SimpleNamespace(selection={"roi_box": roi_selection})
        return chart(*args, **kwargs)

    monkeypatch.setattr(st, "altair_chart", chart_with_drag_event)
    app.session_state["roi_mode_C1"] = "영상에서 드래그"
    app.session_state["show_roi_C1"] = True
    app.run()
    assert not app.exception and previews[-1][1].shape == (43, 56, 3)

    roi_selection.update(x=[20, 40], y=[15, 30])
    app.run()
    original, result, _ = previews[-1]
    assert not app.exception and result.shape == (15, 20, 3)
    with Image.open(BytesIO(original)) as image:
        np.testing.assert_array_equal(result, np.asarray(image))

    roi_selection.clear()
    roi_key = f"C1_{slices[0].series_instance_uid}_{slices[0].sop_instance_uid}"
    app.button(key=f"reset_roi_{roi_key}").click().run()
    assert not app.exception and previews[-1][1] is None
    assert app.button(key="d_processing_save_C1").disabled

    app.radio(key="processing_method_algorithm_C1").set_value("CLAHE 대비 보정").run()
    assert not app.exception and not app.button(key="d_processing_save_C1").disabled


def test_canny_settings_reopen_without_duplicate_widget_warning(viewer, monkeypatch):
    # Streamlit normally reports the duplication warning once per process.
    # Reset the reporting flag so each rerun can be checked independently.
    from streamlit.elements.lib import policies

    app, _, _, _ = viewer

    def checked(widget_app):
        assert not widget_app.exception
        assert not [
            warning.value for warning in widget_app.warning
            if "was created with a default value" in warning.value
            and "b_canny_" in warning.value
        ]

    def rerun(action):
        monkeypatch.setattr(policies, "_shown_default_value_warning", False)
        checked(action())

    rerun(app.run)
    assert app.slider(key="b_canny_threshold_C1").value == (50, 150)
    rerun(lambda: app.slider(key="b_canny_threshold_C1").set_value((35, 120)).run())
    rerun(lambda: app.toggle(key="b_canny_edges_C1").set_value(False).run())
    rerun(lambda: app.toggle(key="b_canny_seg_C1").set_value(False).run())

    # Leaving Canny hides the widgets; returning must preserve all three preferences.
    rerun(lambda: app.radio(key="processing_method_algorithm_C1").set_value("CLAHE 대비 보정").run())
    rerun(lambda: app.radio(key="processing_method_algorithm_C1").set_value("Canny 경계 검출").run())
    assert app.slider(key="b_canny_threshold_C1").value == (35, 120)
    assert not app.toggle(key="b_canny_edges_C1").value
    assert not app.toggle(key="b_canny_seg_C1").value
    rerun(lambda: app.toggle(key="compare_processing_C1").set_value(False).run())
    rerun(lambda: app.toggle(key="compare_processing_C1").set_value(True).run())
    assert app.slider(key="b_canny_threshold_C1").value == (35, 120)
    assert not app.toggle(key="b_canny_edges_C1").value
    assert not app.toggle(key="b_canny_seg_C1").value
