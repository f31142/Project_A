import pytest

from report_store import ReportRepository, ReportError, measurement_snapshot
from workflow_store import DONE, IN_PROGRESS, WAITING, WorkflowError
from test_workflow_store import DB, run, A, R, S
from workflow_store import WorkflowRepository


@pytest.fixture
def repositories():
    flow = WorkflowRepository(DB(), 'server-time', run)
    flow.assign(A, 'C1', 'r')
    return flow, ReportRepository(flow)


def test_snapshot_and_missing_values():
    data = measurement_snapshot({2: 4.2, 1: 4.2, 3: float('nan'), 99: 10}, 7, 3)
    assert data['max_area_slice'] == 1
    assert data['max_tumor_area_cm2'] == 4.2
    assert data['tumor_volume_ml'] == 7
    assert measurement_snapshot({}, 0, 3)['tumor_volume_ml'] is None


def test_report_permissions_and_state(repositories):
    flow, repo = repositories
    assert repo.get_report(A, 'C1') is None
    with pytest.raises(ReportError):
        repo.save_report(R, 'C1', 'too early', {}, None, 1)
    flow.transition(R, 'C1', IN_PROGRESS)
    for user in (A, S):
        with pytest.raises(ReportError):
            repo.save_report(user, 'C1', 'forbidden', {}, None, 1)
    with pytest.raises(WorkflowError):
        repo.get_report(S, 'C1')
    with pytest.raises(ReportError):
        repo.save_report(R, 'C1', '   ', {}, None, 1)
    with pytest.raises(WorkflowError):
        flow.transition(R, 'C1', DONE)
    assert flow.db.docs[('cases','C1')]['review_status'] == IN_PROGRESS
    assert len(flow.history(R, 'C1')) == 2
    flow.db.docs[('cases','C1','review_notes','n1')] = {'text':'note'}
    repo.save_report(R, 'C1', 'first', {2: 4.2}, 8.3, 3, 'series')
    flow.timestamp = 'later'
    repo.save_report(R, 'C1', 'final', {2: 4.2}, 8.3, 3, 'series')
    report = repo.get_report(A, 'C1')
    assert report['text'] == 'final'
    assert report['created_at'] == 'server-time'
    assert report['updated_at'] == 'later'
    assert report['author_uid'] == 'r'
    assert report['author_email'] == R.email
    assert report['note_count'] == 1
    assert report['measurement']['max_area_slice'] == 2
    flow.transition(R, 'C1', DONE)
    assert flow.db.docs[('cases','C1')]['review_status'] == DONE
    with pytest.raises(ReportError):
        repo.save_report(R, 'C1', 'late', {}, None, 1)


def test_demo_report_and_legacy_completed(repositories):
    flow, repo = repositories
    case = 'demo:HCC_001'
    flow.assign(A, case, 'r')
    flow.transition(R, case, IN_PROGRESS)
    repo.save_report(R, case, 'demo', {}, None, 48)
    flow.transition(R, case, DONE)
    assert ('demo_review_workflows',case,'review_reports','summary') in flow.db.docs
    assert ('cases',case) not in flow.db.docs
    flow.db.docs[('cases','C1')]['review_status'] = DONE
    assert repo.get_report(A,'C1') is None


def test_series_mismatch(repositories):
    flow, repo = repositories
    flow.db.docs[('cases','C1')]['series_uid'] = 'expected'
    flow.transition(R,'C1',IN_PROGRESS)
    with pytest.raises(ReportError):
        repo.save_report(R,'C1','report',{},None,1,'wrong')
    assert repo.get_report(R,'C1') is None
