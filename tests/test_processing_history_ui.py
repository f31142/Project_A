"""Saved history display should be readable without changing the stored record."""
from copy import deepcopy
from datetime import datetime, timezone

import pytest
from streamlit.testing.v1 import AppTest

import processing_ui
from test_processing_store import setup, save, png
from test_workflow_store import A


def test_history_time_and_initial_round():
    utc = datetime(2026, 12, 12, 15, 51, 19, 921000, tzinfo=timezone.utc)
    assert processing_ui.format_history_time(utc) == "2026-12-13 00:51:19 KST"
    assert processing_ui.format_history_time(utc.isoformat()) == "2026-12-13 00:51:19 KST"
    assert processing_ui.format_history_time("server-time") == "server-time"
    assert processing_ui.format_history_time("2026-12-12 15:51:19") == "2026-12-12 15:51:19"
    assert processing_ui.format_review_round(0, "ko") == "1차 검토"
    assert processing_ui.format_review_round(1, "ko") == "2차 검토"
    assert processing_ui.format_review_round(2, "en") == "Review round 3"


@pytest.mark.parametrize("parameters,expected", [
    ({"factor": 1.5}, {"밝기 배율": "×1.5"}),
    ({"clip_limit": 4.0, "tile_size": 8.0}, {"대비 제한값": "4", "타일 격자": "8 × 8"}),
    ({"hu_based": True, "d": 9.0, "sigma_space_px": 5.0, "sigma_hu": 60.0},
     {"HU 기준 사용": "사용", "필터 지름": "9 px", "공간 표준편차": "5 px", "HU 차이 허용 정도": "60 HU"}),
    ({"low_threshold": 50.0, "high_threshold": 150.0, "show_canny": True, "show_seg": False,
      "roi_x0": 59.0, "roi_x1": 195.0, "roi_y0": 271.0, "roi_y1": 415.0},
     {"낮은 임계값": "50", "높은 임계값": "150", "Canny 경계": "표시", "SEG 윤곽": "숨김",
      "ROI x 시작 (포함)": "59 px", "ROI x 끝 (미포함)": "195 px",
      "ROI y 시작 (포함)": "271 px", "ROI y 끝 (미포함)": "415 px"}),
    ({"connectivity": 8.0}, {"픽셀 연결 기준": "8방향 (대각선 포함)"}),
    ({"new_parameter": 2.25}, {"new_parameter": "2.25"}),
])
def test_display_all_parameters_without_mutation(parameters, expected):
    before = deepcopy(parameters)
    assert dict(processing_ui.history_parameter_items(parameters, "ko")) == expected
    assert len(processing_ui.history_parameter_items(parameters, "en")) == len(parameters)
    assert parameters == before


def test_render_history_reads_saved_images_and_shows_readable_settings(setup, monkeypatch):
    repo, upload = setup
    params = {"hu_based": True, "d": 9, "sigma_space_px": 5, "sigma_hu": 60}
    rid = save(repo, upload, method="양방향 필터", parameters=params)
    created = datetime(2026, 12, 12, 15, 51, 19, tzinfo=timezone.utc)
    repo.workflow.db.docs[("cases", "C1", "processing_history", rid)]["created_at"] = created
    record_before = deepcopy(repo.history(A, "C1")[0])
    monkeypatch.setattr(processing_ui, "repository", lambda: repo)

    def render():
        from test_workflow_store import A
        from processing_ui import render_history
        render_history(A, {"case_id": "C1", "source": "stored"}, "ko")

    app = AppTest.from_function(render).run()
    assert not app.exception and not app.error and not app.warning
    assert "2026-12-13 00:51:19 KST" in app.selectbox[0].options[0]
    assert any("1차 검토" in caption.value for caption in app.caption)
    assert any("저장된 처리 설정" in caption.value for caption in app.caption)
    assert not app.json
    assert len(app.get("imgs")) == 2
    assert repo.images(A, "C1", rid) == (png(100), png(150))
    assert repo.history(A, "C1")[0] == record_before
