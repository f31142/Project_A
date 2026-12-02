from types import SimpleNamespace
from copy import deepcopy

import pytest

from case_delete import DeleteError, delete_case, upload_path, storage_identity
from case_store import LocalFileStorage
from permissions import User
from workflow_store import WorkflowRepository, WorkflowError

A = User('a', 'a@example.com', 'registrar')
R = User('r', 'r@example.com', 'reviewer')


class Ref:
    def __init__(self, db, path, n=None):
        self.db, self.path, self.n = db, path, n
        self.id = path[-1]

    def collection(self, name):
        return Ref(self.db, self.path + (name,))

    def document(self, name):
        return Ref(self.db, self.path + (name,))

    def get(self, **kwargs):
        value = self.db.docs.get(self.path)
        return SimpleNamespace(exists=value is not None, to_dict=lambda: deepcopy(value))

    def limit(self, n):
        return Ref(self.db, self.path, n)

    def stream(self, **kwargs):
        items = [SimpleNamespace(reference=Ref(self.db, key), id=key[-1]) for key in self.db.docs if key[:-1] == self.path]
        return items[:self.n]

    def collections(self):
        n = len(self.path)
        return [Ref(self.db, self.path + (name,)) for name in sorted({key[n] for key in self.db.docs if key[:n] == self.path and len(key) > n})]


class DB:
    def __init__(self):
        self.docs = {('users', 'a'): {'active': True, 'role': 'registrar'},
                     ('users', 'r'): {'active': True, 'role': 'reviewer'}}

    def collection(self, name):
        return Ref(self, (name,))


class Tx:
    def __init__(self, db):
        self.docs = deepcopy(db.docs)

    def update(self, ref, patch):
        self.docs[ref.path].update(patch)

    def delete(self, ref):
        self.docs.pop(ref.path, None)


def run(db, fn):
    tx = Tx(db)
    result = fn(tx)
    db.docs = tx.docs
    return result


@pytest.fixture
def setup(tmp_path):
    storage = LocalFileStorage(tmp_path / 'local')
    ref = storage.save_upload('C1', [SimpleNamespace(getvalue=lambda: b'CT')], seg_file=SimpleNamespace(getvalue=lambda: b'SEG'))
    db = DB()
    db.docs[('cases', 'C1')] = {'image_ref': ref, 'seg_ref': ref + '/seg/seg.dcm', 'storage_backend': 'jcloud_disk', 'assignee_uid': 'r'}
    for name in ('review_notes', 'review_history', 'review_reports'):
        db.docs[('cases', 'C1', name, 'one')] = {'data': 'keep until delete'}
    db.docs[('cases', 'C2')] = {'image_ref': 'other'}
    return WorkflowRepository(db, 'timestamp', run), storage, ref


def test_removes_files_and_all_case_records(setup):
    repo, storage, ref = setup
    # More than one transaction batch and a second upload are handled safely.
    for n in range(205):
        repo.db.docs[('cases','C1','review_notes',str(n))] = {}
    other = storage.save_upload('C1', [SimpleNamespace(getvalue=lambda: b'other upload')])
    delete_case(repo, storage, A, 'C1', ref)
    assert not storage.path_for(ref).exists()
    assert storage.path_for(other).is_dir()
    assert not any(key[:2] == ('cases', 'C1') for key in repo.db.docs)
    assert ('cases', 'C2') in repo.db.docs
    assert ('users', 'a') in repo.db.docs


def test_removes_empty_case_directory(setup):
    repo, storage, ref = setup
    delete_case(repo, storage, A, 'C1', ref)
    assert not (storage.root / 'cases' / 'C1').exists()


def test_other_server_cannot_delete(setup, tmp_path):
    repo, storage, ref = setup
    other = LocalFileStorage(tmp_path / 'jcloud')
    before = deepcopy(repo.db.docs)
    with pytest.raises(DeleteError, match='not on this server'):
        delete_case(repo, other, A, 'C1', ref)
    assert repo.db.docs == before
    assert storage.path_for(ref).exists()


@pytest.mark.parametrize('user', [R, User('a', 'a@example.com', 'reviewer'), User('missing', 'x@example.com', 'registrar')])
def test_permissions(setup, user):
    repo, storage, ref = setup
    with pytest.raises(WorkflowError):
        delete_case(repo, storage, user, 'C1', ref)
    assert storage.path_for(ref).exists()
    assert 'deletion_token' not in repo.db.docs[('cases', 'C1')]


@pytest.mark.parametrize('ref', ['../outside', 'cases/C2/20261202T123456_abcdef12', 'cases/C1', 'cases/C1/../../outside', '/tmp/outside'])
def test_invalid_paths(setup, ref):
    repo, storage, _ = setup
    with pytest.raises(DeleteError):
        upload_path(storage, 'C1', ref)


def test_symlink_rejected(setup, tmp_path):
    repo, storage, ref = setup
    folder = storage.path_for(ref)
    outside = tmp_path / 'outside'
    folder.rename(outside)
    folder.symlink_to(outside, target_is_directory=True)
    with pytest.raises(DeleteError):
        delete_case(repo, storage, A, 'C1', ref)
    assert (outside / '0001.dcm').exists()


def test_stale_reference_rejected(setup):
    repo, storage, ref = setup
    other = storage.save_upload('C1', [SimpleNamespace(getvalue=lambda: b'new')])
    repo.db.docs[('cases','C1')]['image_ref'] = other
    with pytest.raises(DeleteError, match='changed'):
        delete_case(repo, storage, A, 'C1', ref)
    assert storage.path_for(ref).exists()
    assert storage.path_for(other).exists()


def test_external_seg_refused(setup):
    repo, storage, ref = setup
    repo.db.docs[('cases','C1')]['seg_ref'] = 'assets/test_seg/C1.dcm'
    with pytest.raises(DeleteError, match='outside'):
        delete_case(repo, storage, A, 'C1', ref)
    assert storage.path_for(ref).exists()


def test_retry_after_partial_failure_only_original_server(setup, tmp_path, monkeypatch):
    repo, storage, ref = setup
    real = repo.run_transaction
    def interrupted(db, fn):
        if fn.__name__ == 'remove_batch':
            raise RuntimeError('network interrupted')
        return real(db, fn)
    monkeypatch.setattr(repo, 'run_transaction', interrupted)
    with pytest.raises(RuntimeError):
        delete_case(repo, storage, A, 'C1', ref)
    assert not storage.path_for(ref).exists()
    assert repo.db.docs[('cases', 'C1')]['deletion_token']
    with pytest.raises(WorkflowError):
        repo.require_case(R, 'C1')
    cases = {'C1': {'source': 'stored'}}
    assert repo.visible_cases(R, cases) == {}
    assert repo.visible_cases(A, cases)['C1']['deletion_pending']
    with pytest.raises(WorkflowError):
        repo.assign(A,'C1','r')
    with pytest.raises(DeleteError, match='original storage'):
        delete_case(repo, LocalFileStorage(tmp_path / 'jcloud'), A, 'C1', ref)
    monkeypatch.setattr(repo, 'run_transaction', real)
    delete_case(repo, storage, A, 'C1', ref)
    assert not any(key[:2] == ('cases','C1') for key in repo.db.docs)


def test_unknown_collection_is_not_silently_orphaned(setup):
    repo, storage, ref = setup
    repo.db.docs[('cases','C1','unexpected','record')] = {}
    with pytest.raises(DeleteError, match='Unknown'):
        delete_case(repo, storage, A, 'C1', ref)
    assert storage.path_for(ref).exists()
    assert ('cases','C1','unexpected','record') in repo.db.docs


def test_ct_only_on_jcloud(tmp_path):
    storage = LocalFileStorage(tmp_path / 'jcloud')
    ref = storage.save_upload('C9', [SimpleNamespace(getvalue=lambda: b'CT')])
    db = DB()
    db.docs[('cases','C9')] = {'image_ref':ref,'storage_backend':'jcloud_disk'}
    repo = WorkflowRepository(db, 'timestamp', run)
    delete_case(repo, storage, A, 'C9', ref)
    assert not storage.path_for(ref).exists()
    assert ('cases','C9') not in db.docs


def test_nested_records_are_not_orphaned(setup):
    repo, storage, ref = setup
    repo.db.docs[('cases','C1','review_notes','one','nested','record')] = {}
    with pytest.raises(DeleteError, match='Nested'):
        delete_case(repo, storage, A, 'C1', ref)
    assert storage.path_for(ref).exists()
