"""검토 상태에 따른 메모 입력 및 기존 기록 조회를 확인합니다."""
import pytest
from streamlit.testing.v1 import AppTest

import review_ui
from review_store import ReviewRepository
from test_workflow_store import A, R, DB, run
from workflow_store import DONE, IN_PROGRESS, WAITING, WorkflowRepository


@pytest.mark.parametrize("user", [A, R])
@pytest.mark.parametrize("status", [WAITING, IN_PROGRESS, DONE])
def test_note_form_only_for_active_review(user, status, monkeypatch):
    db = DB()
    db.docs[("cases", "C1")].update(assignee_uid=R.uid, review_status=IN_PROGRESS)
    workflow = WorkflowRepository(db, "server-time", run)
    repository = ReviewRepository(db, "server-time", workflow)
    repository.save_note(R, "C1", 1, "existing note")
    db.docs[("cases", "C1")]["review_status"] = status
    monkeypatch.setattr(review_ui, "_repository", lambda: repository)

    app = AppTest.from_string(f"""
from pathlib import Path
from permissions import User
from review_ui import render_review_notes

render_review_notes(
    User({user.uid!r}, {user.email!r}, {user.role!r}),
    "C1", 1, "slice_C1", 1, "<div>Notes</div>", lambda *args, **kwargs: None,
    (), {{}}, {{}}, Path("."), "ko", review_status={status!r},
)
""").run()

    assert not app.exception
    assert not app.error
    assert any(text.value == "existing note" for text in app.text)
    can_write = user == R and status == IN_PROGRESS
    assert any(button.label == "메모 저장" for button in app.button) == can_write
    assert bool(app.text_area) == can_write
