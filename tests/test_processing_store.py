from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image

from case_store import LocalFileStorage
from processing_store import ProcessingRepository, ProcessingError
from test_workflow_store import DB, run, A, R, S
from workflow_store import WorkflowRepository, WorkflowError, IN_PROGRESS, DONE


def png(value):
    buf = BytesIO()
    Image.new('L', (8, 8), value).save(buf, format='PNG')
    return buf.getvalue()


@pytest.fixture
def setup(tmp_path):
    storage = LocalFileStorage(tmp_path / 'local')
    upload = storage.save_upload('C1', [SimpleNamespace(getvalue=lambda: b'CT')])
    db = DB()
    db.docs[('cases','C1')].update(image_ref=upload, storage_backend='jcloud_disk',
                                  series_uid='1.2.3', slice_count=1, assignee_uid='r', review_status=IN_PROGRESS)
    flow = WorkflowRepository(db, 'server-time', run)
    return ProcessingRepository(flow, storage), upload


def save(repo, upload, user=R, **kwargs):
    args = dict(slice_number=1, series_uid='1.2.3', sop_uid='1.2.4', method='밝기 보정',
                parameters={'factor':1.5}, original_png=png(100), result_png=png(150))
    args.update(kwargs)
    return repo.save(user, 'C1', upload, **args)


def test_save_and_retrieve(setup):
    repo, upload = setup
    rid = save(repo, upload)
    row = repo.history(A,'C1')[0]
    assert row['record_id'] == rid and row['algorithm'] == 'brightness'
    assert row['parameters'] == {'factor':1.5} and row['author_email'] == R.email
    assert row['created_at'] == 'server-time' and row['slice_number'] == 1
    assert repo.images(R,'C1',rid) == (png(100), png(150))
    assert repo.images(A,'C1',rid) == (png(100), png(150))
    assert repo.storage.path_for(row['result_ref']).is_file()
    assert save(repo, upload) != rid
    assert len(repo.history(A,'C1')) == 2


@pytest.mark.parametrize('actor',[A,S])
def test_write_permissions(setup, actor):
    repo, upload = setup
    with pytest.raises(WorkflowError):
        save(repo, upload, actor)
    assert not (repo.storage.path_for(upload)/'processing').exists()
    assert not repo.history(R,'C1')


def test_read_permissions_and_completed(setup):
    repo, upload = setup
    rid = save(repo, upload)
    repo.workflow.db.docs[('cases','C1')]['review_status'] = DONE
    assert repo.images(R,'C1',rid) == (png(100), png(150))
    with pytest.raises(ProcessingError):
        save(repo, upload)
    with pytest.raises(WorkflowError):
        repo.history(S,'C1')
    with pytest.raises(WorkflowError):
        repo.images(S,'C1',rid)


@pytest.mark.parametrize('patch',[{'slice_number':2},{'series_uid':'wrong'},{'parameters':{'factor':float('nan')}}, {'method':'unknown'}, {'result_png':b'invalid'}])
def test_invalid_input(setup, patch):
    repo, upload = setup
    with pytest.raises(ProcessingError):
        save(repo, upload, **patch)
    assert not repo.history(A,'C1')


def test_other_server_and_tampered_image(setup, tmp_path):
    repo, upload = setup
    rid = save(repo, upload)
    other = ProcessingRepository(repo.workflow, LocalFileStorage(tmp_path/'jcloud'))
    assert other.history(A,'C1')[0]['record_id'] == rid
    with pytest.raises(ProcessingError):
        other.images(A,'C1',rid)
    with pytest.raises(ProcessingError):
        save(other, upload)
    row = repo.history(A,'C1')[0]
    repo.storage.path_for(row['result_ref']).write_bytes(png(255))
    with pytest.raises(ProcessingError, match='integrity'):
        repo.images(A,'C1',rid)


def test_pending_delete_and_unsafe_ref(setup):
    repo, upload = setup
    rid = save(repo, upload)
    with pytest.raises(ProcessingError):
        repo.images(R,'C1','../bad')
    repo.workflow.db.docs[('cases','C1')]['deletion_token'] = 'token'
    for fn in (lambda: save(repo, upload), lambda: repo.images(R,'C1',rid), lambda: repo.history(A,'C1')):
        with pytest.raises(WorkflowError):
            fn()


def test_stale_transaction_cleans_files(setup):
    repo, upload = setup
    real = repo.workflow.run_transaction
    def changed(db, operation):
        db.docs[('cases','C1')]['review_revision'] = 1
        return real(db, operation)
    repo.workflow.run_transaction = changed
    with pytest.raises(ProcessingError):
        save(repo, upload)
    assert not list((repo.storage.path_for(upload)/'processing').iterdir())
    assert not repo.history(A,'C1')


def test_uncertain_commit_preserves_images(setup):
    repo, upload = setup
    real = repo.workflow.run_transaction
    def uncertain(db, operation):
        real(db, operation)
        raise RuntimeError('network response lost')
    repo.workflow.run_transaction = uncertain
    with pytest.raises(RuntimeError):
        save(repo, upload)
    row = repo.history(A,'C1')[0]
    assert repo.images(A,'C1',row['record_id']) == (png(100),png(150))


def test_case_deletion_removes_processing_files_and_metadata(tmp_path):
    from case_delete import delete_case
    from test_case_delete import DB as DeleteDB, run as delete_run
    storage = LocalFileStorage(tmp_path / 'local')
    upload = storage.save_upload('C1', [SimpleNamespace(getvalue=lambda: b'CT')])
    db = DeleteDB()
    db.docs[('cases','C1')] = {'image_ref':upload, 'storage_backend':'jcloud_disk', 'assignee_uid':'r'}
    folder = storage.path_for(upload) / 'processing' / ('a'*32)
    folder.mkdir(parents=True)
    (folder/'original.png').write_bytes(png(100))
    (folder/'result.png').write_bytes(png(150))
    db.docs[('cases','C1','processing_history','a'*32)] = {'result_ref':str(folder/'result.png')}
    flow = WorkflowRepository(db,'server-time',delete_run)
    delete_case(flow, storage, A, 'C1', upload)
    assert not folder.exists()
    assert not any(key[:2] == ('cases','C1') for key in db.docs)
