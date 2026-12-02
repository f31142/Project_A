"""Permanent deletion of one registered upload on its owning storage server."""
import re
import shutil
from uuid import uuid4

from case_validation import validate_case_id_format
from permissions import REGISTER
from workflow_store import WorkflowError, _read

# These are the case-level subcollections written by the current application.
CHILDREN = ('review_notes', 'review_history', 'review_reports', 'processing_history')
BATCH_SIZE = 100


class DeleteError(WorkflowError):
    pass


def upload_path(storage, case_id, image_ref):
    """Only an exact, non-symlink upload directory belonging to this case."""
    if not isinstance(case_id, str) or not case_id or validate_case_id_format(case_id):
        raise DeleteError('Invalid registered case ID.')
    if not isinstance(image_ref, str) or not re.fullmatch(
        rf'cases/{re.escape(case_id)}/[0-9]{{8}}T[0-9]{{6}}_[0-9a-f]{{8}}', image_ref
    ):
        raise DeleteError('Invalid upload path; deletion refused.')
    path = storage.root / image_ref
    if path.resolve() != path or path != storage.path_for(image_ref):
        raise DeleteError('Symlink or unsafe storage path; deletion refused.')
    return path


def storage_identity(storage):
    """Persistent random identifier, needed to resume only on the original disk."""
    storage.root.mkdir(parents=True, exist_ok=True)
    marker = storage.root / '.case_storage_id'
    if marker.is_symlink():
        raise DeleteError('Unsafe storage identity.')
    try:
        with marker.open('x', encoding='ascii') as handle:
            handle.write(uuid4().hex)
    except FileExistsError:
        pass
    value = marker.read_text(encoding='ascii').strip()
    if not re.fullmatch('[0-9a-f]{32}', value):
        raise DeleteError('Invalid storage identity; retry on the original server.')
    return value


def delete_case(workflow, storage, user, case_id, expected_ref):
    """Mark deleting, remove local files and children, then delete parent.

    A durable marker blocks writes, reserves the ID and permits retry after
    partial failure. Every child batch and final delete checks the marker in a
    transaction so a concurrent retry cannot delete a newly registered case.
    """
    folder = upload_path(storage, case_id, expected_ref)
    # Authorize before even creating the storage marker.
    workflow._actor(user, REGISTER)
    disk_id = storage_identity(storage)
    new_token = uuid4().hex

    def claim(tx):
        workflow._actor(user, REGISTER, tx)
        ref, data, stored = workflow._case(case_id, tx)
        if not stored or data.get('image_ref') != expected_ref:
            raise DeleteError('Case changed; refresh the list.')
        if data.get('storage_backend') != 'jcloud_disk':
            raise DeleteError('Unsupported storage backend.')
        if data.get('seg_ref') not in (None, '', f'{expected_ref}/seg/seg.dcm'):
            raise DeleteError('SEG is outside the upload folder; deletion refused.')
        if data.get('deletion_token'):
            if data.get('deletion_storage_id') != disk_id:
                raise DeleteError('Resume deletion on the original storage server.')
            return data['deletion_token']
        # Never remove shared Firestore metadata when files are on the other server.
        if not folder.is_dir() or not any(p.is_file() and not p.is_symlink() for p in folder.glob('*.dcm')):
            raise DeleteError('CT files are not on this server; use the original web server.')
        tx.update(ref, {'deletion_token': new_token, 'deletion_storage_id': disk_id,
                        'deletion_started_at': workflow.timestamp, 'deletion_started_by': user.uid})
        return new_token

    token = workflow.transaction(claim)
    ref = workflow.db.collection('cases').document(case_id)

    def guard(tx):
        workflow._actor(user, REGISTER, tx)
        data = _read(ref, tx)
        if (not data or data.get('image_ref') != expected_ref
                or data.get('deletion_token') != token or data.get('deletion_storage_id') != disk_id):
            raise DeleteError('Deletion marker changed; refresh the list.')

    # Refuse unknown child collections rather than silently orphaning records.
    if any(col.id not in CHILDREN for col in ref.collections()):
        raise DeleteError('Unknown case subcollection; manual inspection required.')
    # Current children are flat. Refuse nested data instead of orphaning it.
    for name in CHILDREN:
        for snap in ref.collection(name).stream(timeout=10):
            if any(snap.reference.collections()):
                raise DeleteError('Nested case records require manual inspection.')

    # The reference is unique to this upload. Recheck path after claiming.
    folder = upload_path(storage, case_id, expected_ref)
    if folder.exists():
        try:
            shutil.rmtree(folder)
        except FileNotFoundError:
            if folder.exists():
                raise
    try:
        folder.parent.rmdir()  # only if empty; never delete another upload
    except OSError:
        pass

    for name in CHILDREN:
        def remove_batch(tx):
            guard(tx)
            docs = list(ref.collection(name).limit(BATCH_SIZE).stream(transaction=tx, timeout=10))
            for snap in docs:
                tx.delete(snap.reference)
            return len(docs)
        while workflow.transaction(remove_batch):
            pass

    def finish(tx):
        guard(tx)
        # Recheck all known collections within the same transaction.
        for name in CHILDREN:
            if list(ref.collection(name).limit(1).stream(transaction=tx, timeout=10)):
                raise DeleteError('Case records remain; retry deletion.')
        tx.delete(ref)

    workflow.transaction(finish)
