from copy import deepcopy
from types import SimpleNamespace

import pytest

from permissions import User
from workflow_store import WorkflowRepository, WorkflowError, WAITING, IN_PROGRESS, DONE


class Ref:
    def __init__(self, db, path):
        self.db, self.path = db, path
    def collection(self, name):
        return Ref(self.db, self.path + (name,))
    def document(self, name):
        return Ref(self.db, self.path + (name,))
    def get(self, **kwargs):
        value = self.db.docs.get(self.path)
        return SimpleNamespace(exists=value is not None, to_dict=lambda: deepcopy(value))
    def order_by(self, field):
        return self
    def stream(self, **kwargs):
        return [SimpleNamespace(id=key[-1], to_dict=lambda value=value: deepcopy(value))
                for key, value in self.db.docs.items() if key[:-1] == self.path]


class DB:
    def __init__(self):
        self.docs = {('users','a'): {'active': True,'role':'registrar'},
                     ('users','r'): {'active': True,'role':'reviewer'},
                     ('users','s'): {'active': True,'role':'reviewer'},
                     ('users','x'): {'active': False,'role':'reviewer'},
                     ('cases','C1'): {'review_status':WAITING,'assignee_uid':None,'image_ref':'keep'}}
    def collection(self, name):
        return Ref(self, (name,))


class Tx:
    def __init__(self, db):
        self.docs = deepcopy(db.docs)
    def update(self, ref, data):
        self.docs[ref.path].update(data)
    def set(self, ref, data, merge=False):
        self.docs.setdefault(ref.path, {}).update(data)
    def create(self, ref, data):
        assert ref.path not in self.docs
        self.docs[ref.path] = data


def run(db, fn):
    tx = Tx(db)
    result = fn(tx)
    db.docs = tx.docs
    return result


A = User('a','a@example.com','registrar')
R = User('r','r@example.com','reviewer')
S = User('s','s@example.com','reviewer')


@pytest.fixture
def repo():
    return WorkflowRepository(DB(), 'server-time', run)


def test_active_reviewers_only(repo):
    assert repo.reviewers(A) == ['r','s']
    with pytest.raises(WorkflowError):
        repo.reviewers(R)


def test_unassigned_hidden_then_assigned(repo):
    cases = {'C1': {'case_id':'C1','source':'stored'}, 'demo:HCC_001': {'source':'demo'}}
    assert repo.visible_cases(R, cases) == {}
    assert len(repo.visible_cases(A, cases)) == 2
    repo.assign(A,'C1','r')
    assert list(repo.visible_cases(R,cases)) == ['C1']
    assert repo.visible_cases(S,cases) == {}
    assert repo.db.docs[('cases','C1')]['image_ref'] == 'keep'
    with pytest.raises(WorkflowError):
        repo.require_case(S,'C1')


def test_transitions_and_history_atomic(repo):
    repo.assign(A,'C1','r')
    with pytest.raises(WorkflowError):
        repo.transition(R,'C1',DONE)
    with pytest.raises(WorkflowError):
        repo.transition(S,'C1',IN_PROGRESS)
    with pytest.raises(WorkflowError):
        repo.transition(A,'C1',IN_PROGRESS)
    repo.transition(R,'C1',IN_PROGRESS)
    with pytest.raises(WorkflowError):
        repo.assign(A,'C1','s')
    with pytest.raises(WorkflowError):
        repo.transition(R,'C1',DONE)
    from report_store import ReportRepository
    ReportRepository(repo).save_report(R,'C1','Reviewed',{},None,1)
    repo.transition(R,'C1',DONE)
    with pytest.raises(WorkflowError):
        repo.transition(R,'C1',DONE)
    assert repo.db.docs[('cases','C1')]['review_status'] == DONE
    history = repo.history(R,'C1')
    assert [e['event'] for e in history] == ['assignment','status','status']
    assert history[-1]['from_status'] == IN_PROGRESS
    assert history[-1]['to_status'] == DONE
    assert history[-1]['author_uid'] == 'r'
    assert history[-1]['created_at'] == 'server-time'


def test_inactive_and_reassignment(repo):
    with pytest.raises(WorkflowError):
        repo.assign(A,'C1','x')
    repo.assign(A,'C1','r')
    repo.assign(A,'C1','s')
    with pytest.raises(WorkflowError):
        repo.require_case(R,'C1')
    repo.db.docs[('users','s')]['active'] = False
    with pytest.raises(WorkflowError):
        repo.transition(S,'C1',IN_PROGRESS)
    assert repo.db.docs[('cases','C1')]['review_status'] == WAITING


def test_demo_workflow_preserves_demo_identity(repo):
    case = 'demo:HCC_001'
    repo.assign(A,case,'r')
    repo.transition(R,case,IN_PROGRESS)
    assert ('cases',case) not in repo.db.docs
    assert repo.db.docs[('demo_review_workflows',case)]['review_status'] == IN_PROGRESS
    assert list(repo.visible_cases(R,{case:{'source':'demo'}})) == [case]
    with pytest.raises(WorkflowError):
        repo.assign(A,'unknown','r')


def test_stale_demo_record_not_exposed(repo):
    repo.db.docs[('cases','HCC_004')] = {'assignee_uid':'r'}
    assert not repo.visible_cases(R,{'HCC_004':{'source':'demo'}})


def test_registration_preserves_selected_assignee(tmp_path):
    from case_store import InMemoryCaseRepository, LocalFileStorage, register_case
    class Upload:
        name = 'test.dcm'
        def getvalue(self):
            return b'test'
    cases = InMemoryCaseRepository()
    stored = register_case(cases, LocalFileStorage(tmp_path), 'HCC_099', '치료 전 CT',
                           [Upload()], created_by='a', assignee_uid='r')
    assert stored['assignee_uid'] == 'r'
    assert cases.get('HCC_099')['created_by'] == 'a'
    assert cases.get('HCC_099')['review_status'] == WAITING
