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


def test_reopen_preserves_report_notes_and_requires_fresh_report(repositories):
    from workflow_store import report_ready
    flow, repo = repositories
    flow.transition(R, 'C1', IN_PROGRESS)
    flow.db.docs[('cases','C1','review_notes','n1')] = {'text':'keep'}
    repo.save_report(R, 'C1', 'first review', {1: 3}, 5, 2)
    flow.transition(R, 'C1', DONE)
    prior = repo.get_report(R, 'C1')
    for actor in (A, S):
        with pytest.raises(WorkflowError):
            flow.reopen(actor, 'C1')
    with pytest.raises(WorkflowError):
        flow.transition(R, 'C1', IN_PROGRESS)  # stale Start button
    flow.reopen(R, 'C1')
    case = flow.db.docs[('cases','C1')]
    assert case['review_status'] == IN_PROGRESS and case['review_revision'] == 1
    assert case['assignee_uid'] == 'r'
    assert flow.visible_cases(R, {'C1': {'source':'stored'}})['C1']['review_revision'] == 1
    assert repo.get_report(R, 'C1') == prior
    assert flow.db.docs[('cases','C1','review_reports','revision_0')] == prior
    assert flow.db.docs[('cases','C1','review_notes','n1')]['text'] == 'keep'
    assert flow.history(R,'C1')[-1]['action'] == 'reopen'
    assert not report_ready(prior, R, 'C1', 1)
    with pytest.raises(WorkflowError):
        flow.transition(R,'C1',DONE)
    with pytest.raises(WorkflowError):
        flow.reopen(R,'C1')
    repo.save_report(R,'C1','second review', {1: 4}, 6, 2)
    assert report_ready(repo.get_report(R,'C1'), R,'C1',1)
    flow.transition(R,'C1',DONE)
    flow.reopen(R,'C1')
    assert flow.db.docs[('cases','C1','review_reports','revision_1')]['text'] == 'second review'
    assert flow.db.docs[('cases','C1','review_reports','revision_0')]['text'] == 'first review'
    with pytest.raises(WorkflowError):
        flow.transition(R,'C1',DONE)


def test_reopen_legacy_completed_without_report(repositories):
    flow, repo = repositories
    flow.db.docs[('cases','C1')]['review_status'] = DONE
    flow.reopen(R,'C1')
    assert repo.get_report(R,'C1') is None
    with pytest.raises(WorkflowError):
        flow.transition(R,'C1',DONE)
    repo.save_report(R,'C1','legacy re-review',{},None,1)
    flow.transition(R,'C1',DONE)
    assert flow.db.docs[('cases','C1')]['review_status'] == DONE


def test_reopen_rejects_waiting_and_inactive(repositories):
    flow, _ = repositories
    with pytest.raises(WorkflowError):
        flow.reopen(R,'C1')
    flow.db.docs[('cases','C1')]['review_status'] = DONE
    flow.db.docs[('users','r')]['active'] = False
    with pytest.raises(WorkflowError):
        flow.reopen(R,'C1')
    assert flow.db.docs[('cases','C1')]['review_status'] == DONE
