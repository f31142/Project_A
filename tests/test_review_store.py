from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from permissions import User
from review_store import ReviewRepository, ReviewStoreError, build_note, measurement_slice
from workflow_store import DONE, IN_PROGRESS, WAITING, WorkflowError, WorkflowRepository
from test_workflow_store import A, R, DB, run

REVIEWER = User('r1', 'r@example.com', 'reviewer')
REGISTRAR = User('r2', 'a@example.com', 'registrar')
CASE = 'demo:HCC_001'


def measurement():
    return {'case_id': CASE, 'slice_number': 27, 'source': 'synthetic_dicom',
            'series_uid': 'series', 'sop_uid': 'sop27', 'image_sha256': None,
            'tumor_area_cm2': 4.25, 'tumor_volume_ml': 18.72,
            'roi': {'bounds': {'x0': 1, 'y0': 2, 'x1': 4, 'y1': 5},
                    'pixel_count': 9, 'mean_brightness': 32.0, 'area_mm2': 4.0}}


def test_selected_slice_not_current_slice_and_snapshot():
    selected = measurement()
    data = build_note(REVIEWER, CASE, 42, ' test ', selected)
    assert data['slice_number'] == 27
    assert data['author_uid'] == 'r1'
    assert data['author_role'] == 'reviewer'
    assert data['text'] == 'test'
    selected['roi']['bounds']['x0'] = 10
    assert data['measurement']['roi']['bounds']['x0'] == 1


def test_note_without_measurement():
    data = build_note(REVIEWER, CASE, 42, 'note')
    assert data['slice_number'] == 42
    assert data['measurement'] is None


@pytest.mark.parametrize('user', [REGISTRAR, None])
def test_unauthorized_write_never_touches_db(user):
    db = Mock()
    with pytest.raises(ReviewStoreError):
        ReviewRepository(db, object()).save_note(user, CASE, 42, 'note')
    db.collection.assert_not_called()


@pytest.mark.parametrize('text', ['', '   ', 'a' * 4001])
def test_invalid_note(text):
    with pytest.raises(ReviewStoreError):
        build_note(REVIEWER, CASE, 42, text)


def test_wrong_case_rejected():
    with pytest.raises(ReviewStoreError):
        build_note(REVIEWER, 'HCC_004', 42, 'note', measurement())


@pytest.mark.parametrize('number', [0, -1, True, '27'])
def test_invalid_slice_rejected(number):
    with pytest.raises(ReviewStoreError):
        build_note(REVIEWER, CASE, number, 'note')


def test_save_path_and_server_timestamp():
    db = Mock()
    stamp = object()
    workflow = Mock()
    tx = Mock()
    workflow.transaction.side_effect = lambda operation: operation(tx)
    workflow.require_case.return_value = (Mock(), {'review_status': IN_PROGRESS}, True)
    repo = ReviewRepository(db, stamp, workflow)
    note_id = repo.save_note(REVIEWER, CASE, 42, 'note', measurement())
    db.collection.assert_called_once_with('cases')
    db.collection.return_value.document.assert_called_once_with(CASE)
    collection = db.collection.return_value.document.return_value.collection
    collection.assert_called_once_with('review_notes')
    collection.return_value.document.assert_called_once_with(note_id)
    workflow.require_case.assert_called_once_with(REVIEWER, CASE, "review", tx)
    ref, data = tx.create.call_args.args
    assert ref is collection.return_value.document.return_value
    assert data['created_at'] is stamp
    assert data['slice_number'] == 27


@pytest.mark.parametrize('status', [WAITING, DONE, None])
def test_note_write_requires_in_progress(status):
    db = DB()
    db.docs[('cases', 'C1')].update(assignee_uid=R.uid, review_status=status)
    workflow = WorkflowRepository(db, 'server-time', run)
    repo = ReviewRepository(db, 'server-time', workflow)
    with pytest.raises(ReviewStoreError, match='only during review'):
        repo.save_note(R, 'C1', 1, 'note')
    assert repo.list_notes(R, 'C1') == []


def test_completed_notes_stay_readable_and_reopen_allows_new_note():
    from report_store import ReportRepository

    db = DB()
    workflow = WorkflowRepository(db, 'server-time', run)
    repo = ReviewRepository(db, 'server-time', workflow)
    workflow.assign(A, 'C1', R.uid)
    workflow.transition(R, 'C1', IN_PROGRESS)
    repo.save_note(R, 'C1', 1, 'first review')
    ReportRepository(workflow).save_report(R, 'C1', 'summary', {}, None, 1)
    workflow.transition(R, 'C1', DONE)
    with pytest.raises(ReviewStoreError, match='only during review'):
        repo.save_note(R, 'C1', 1, 'blocked')
    assert [n['text'] for n in repo.list_notes(R, 'C1')] == ['first review']
    workflow.reopen(R, 'C1')
    repo.save_note(R, 'C1', 1, 'second review')
    assert [n['text'] for n in repo.list_notes(R, 'C1')] == ['first review', 'second review']


def test_read_both_roles_and_preserve_document_id():
    db = Mock()
    snapshot = Mock(id='note1')
    snapshot.to_dict.return_value = {'slice_number': 27, 'text': 'note'}
    query = db.collection.return_value.document.return_value.collection.return_value.order_by
    query.return_value.stream.return_value = [snapshot]
    workflow = Mock()
    repo = ReviewRepository(db, object(), workflow)
    for user in (REGISTRAR, REVIEWER):
        assert repo.list_notes(user, CASE)[0]['note_id'] == 'note1'
    query.assert_called_with('created_at')


def test_read_requires_login():
    db = Mock()
    with pytest.raises(ReviewStoreError):
        ReviewRepository(db, object()).list_notes(None, CASE)
    db.collection.assert_not_called()


def test_db_error_does_not_claim_saved():
    db = Mock()
    workflow = Mock()
    workflow.transaction.side_effect = RuntimeError('secret')
    with pytest.raises(ReviewStoreError, match='Could not confirm'):
        ReviewRepository(db, object(), workflow).save_note(REVIEWER, CASE, 42, 'note')

def test_unassigned_reviewer_cannot_save_or_read():
    db, workflow = Mock(), Mock()
    workflow.transaction.side_effect = lambda operation: operation(Mock())
    workflow.require_case.side_effect = WorkflowError('not assigned')
    repo = ReviewRepository(db, object(), workflow)
    with pytest.raises(ReviewStoreError):
        repo.save_note(REVIEWER, CASE, 42, 'note')
    with pytest.raises(ReviewStoreError):
        repo.list_notes(REVIEWER, CASE)
    db.collection.assert_not_called()


def test_dicom_navigation_checks_uid():
    note = build_note(REVIEWER, CASE, 42, 'note', measurement())
    slices = [SimpleNamespace(series_instance_uid='series', sop_instance_uid=f'sop{i}') for i in range(1, 51)]
    assert measurement_slice(note, 50, slices, lambda n: None) == 27
    slices[26].sop_instance_uid = 'different'
    assert measurement_slice(note, 50, slices, lambda n: None) is None
    assert measurement_slice(note, 20, slices, lambda n: None) is None


def test_png_navigation_requires_matching_hash():
    selected = measurement()
    selected.update(source='uploaded_png', image_sha256='hash')
    note = build_note(REVIEWER, CASE, 42, 'note', selected)
    assert measurement_slice(note, 50, (), lambda n: 'hash') == 27
    assert measurement_slice(note, 50, (), lambda n: None) is None
