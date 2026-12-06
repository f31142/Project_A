from unittest.mock import Mock

import numpy as np
import pytest
from streamlit.testing.v1 import AppTest

import ai_segmentation_ui as ui
from permissions import REVIEW, REVIEWER, User


def roi_screen():
    from io import BytesIO

    import numpy as np
    import streamlit as st
    from PIL import Image

    from ai_segmentation_ui import render_ai_contour

    gray = np.full((12, 16), st.session_state.get("brightness", 90), dtype=np.uint8)
    image = BytesIO()
    Image.fromarray(gray).save(image, format="PNG")
    render_ai_contour(
        st.container(), roi_key=st.session_state.get("slice_id", "A-1"),
        bounds=st.session_state.get("bounds"), gray=gray, original_bytes=image.getvalue(),
        slice_number=1, lang="ko",
    )


@pytest.fixture
def screen(monkeypatch):
    mask = np.zeros((12, 16), dtype=bool)
    mask[2:9, 3:10] = True
    predict = Mock(return_value=mask)
    monkeypatch.setattr(ui, "_model", lambda: object())
    monkeypatch.setattr(ui, "predict_slice_mask", predict)
    reviewer = User("demo", "", REVIEWER)
    monkeypatch.setattr(ui.auth_ui, "require_permission", lambda p: reviewer if p == REVIEW else None)
    return AppTest.from_function(roi_screen), predict


@pytest.mark.parametrize(("field", "value"), [
    ("bounds", (5, 12, 2, 9)), ("bounds", None), ("slice_id", "A-2"),
    ("slice_id", "B-1"), ("brightness", 120),
])
def test_result_survives_rerun_only_for_the_same_selection(screen, field, value):
    app, predict = screen
    app.run()
    assert app.button[0].disabled
    app.session_state["bounds"] = (3, 10, 2, 9)
    app.run()
    predict.assert_not_called()
    app.button[0].click().run()
    app.run()
    predict.assert_called_once()
    assert len(app.get("imgs")) == 1
    assert app.session_state[ui.RESULT_KEY]["mask"].any()

    app.session_state[field] = value
    app.run()
    assert not app.exception and not app.get("imgs")
    assert ui.RESULT_KEY not in app.session_state
    predict.assert_called_once()


@pytest.mark.parametrize(("outcome", "message"), [
    (FileNotFoundError(), "모델 가중치"), (ImportError(), "AI 실행 패키지"),
    (RuntimeError(), "윤곽을 추정하지 못했어요"),
])
def test_failed_retry_clears_the_previous_contour(screen, outcome, message):
    app, predict = screen
    app.session_state["bounds"] = (3, 10, 2, 9)
    app.run().button[0].click().run()
    predict.side_effect = outcome
    app.button[0].click().run()
    assert not app.exception and not app.get("imgs")
    assert ui.RESULT_KEY not in app.session_state
    assert message in (list(app.warning) + list(app.error))[0].value


def test_empty_prediction_and_permission_check(screen, monkeypatch):
    app, predict = screen
    app.session_state["bounds"] = (3, 10, 2, 9)
    monkeypatch.setattr(ui.auth_ui, "require_permission", lambda _: None)
    app.run().button[0].click().run()
    predict.assert_not_called()
    monkeypatch.setattr(ui.auth_ui, "require_permission", lambda _: object())
    predict.return_value = np.zeros((12, 16), dtype=bool)
    app.button[0].click().run()
    assert not app.exception and not app.get("imgs")
    assert "비어 있어요" in app.info[0].value
