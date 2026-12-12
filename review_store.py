"""D 담당: 검토 메모와 선택된 측정 근거의 Firestore 영구 저장."""
from copy import deepcopy
from uuid import uuid4

from permissions import REVIEW, VIEW, can
from workflow_store import IN_PROGRESS, WorkflowRepository, WorkflowError


class ReviewStoreError(Exception):
    pass


def _check_case_id(case_id):
    if not isinstance(case_id, str) or not case_id or '/' in case_id or case_id in ('.', '..'):
        raise ReviewStoreError('Invalid case ID.')


def _check_slice(number):
    if type(number) is not int or number < 1:
        raise ReviewStoreError('Invalid slice number.')


def build_note(user, case_id, current_slice, text, measurement=None):
    """선택된 측정값이 있으면 현재 단면이 아니라 측정 당시 단면을 기록한다."""
    if not can(user, REVIEW):
        raise ReviewStoreError('Review permission required.')
    _check_case_id(case_id)
    _check_slice(current_slice)
    if not isinstance(text, str) or not text.strip() or len(text.strip()) > 4000:
        raise ReviewStoreError('Note must contain 1–4000 characters.')
    number = current_slice
    if measurement is not None:
        if not isinstance(measurement, dict) or measurement.get('case_id') != case_id:
            raise ReviewStoreError('Measurement belongs to a different case.')
        number = measurement.get('slice_number')
        _check_slice(number)
    return {
        'case_id': case_id,
        'slice_number': number,
        'text': text.strip(),
        'author_uid': user.uid,
        'author_role': user.role,
        'author_email': user.email,
        'measurement': deepcopy(measurement),
    }


class ReviewRepository:
    def __init__(self, db, server_timestamp, workflow=None):
        self.db = db
        self.server_timestamp = server_timestamp
        self.workflow = workflow or WorkflowRepository(db, server_timestamp)

    def _collection(self, case_id):
        _check_case_id(case_id)
        return self.db.collection('cases').document(case_id).collection('review_notes')

    def save_note(self, user, case_id, current_slice, text, measurement=None):
        data = build_note(user, case_id, current_slice, text, measurement)
        data['created_at'] = self.server_timestamp
        note_id = uuid4().hex
        def operation(transaction):
            _, case, _ = self.workflow.require_case(user, case_id, REVIEW, transaction)
            if case.get('review_status') != IN_PROGRESS:
                raise WorkflowError('Notes can be saved only during review.')
            transaction.create(self._collection(case_id).document(note_id), data)
        try:
            self.workflow.transaction(operation)
        except WorkflowError as error:
            raise ReviewStoreError(str(error)) from None
        except Exception:
            raise ReviewStoreError('Could not confirm note save. Check the saved list before retrying.') from None
        return note_id

    def list_notes(self, user, case_id):
        if not can(user, VIEW):
            raise ReviewStoreError('View permission required.')
        _check_case_id(case_id)
        try:
            self.workflow.require_case(user, case_id, VIEW)
            snapshots = self._collection(case_id).order_by('created_at').stream(timeout=10)
            return [dict(snapshot.to_dict(), note_id=snapshot.id) for snapshot in snapshots]
        except Exception:
            raise ReviewStoreError('Could not load notes.') from None


def make_review_repository():
    """인증 모듈이 초기화한 A 파트의 Firebase 앱을 그대로 재사용한다."""
    import firebase_admin
    from firebase_admin import firestore

    app = firebase_admin.get_app('case_store')
    return ReviewRepository(firestore.client(app), firestore.SERVER_TIMESTAMP)


def measurement_slice(note, total_slices, dicom_slices, png_hash_at):
    """저장된 영상 식별자와 일치하는 단면 번호만 반환. 번호는 1부터 시작."""
    number = note.get('slice_number')
    if type(number) is not int or not 1 <= number <= total_slices:
        return None
    saved = note.get('measurement')
    if saved is None:
        return number  # 일반 메모에는 영상 식별자가 없다.
    if not isinstance(saved, dict) or saved.get('slice_number') != number:
        return None
    if saved.get('source') in ('dicom', 'synthetic_dicom'):
        if number > len(dicom_slices):
            return None
        ct = dicom_slices[number - 1]
        if (saved.get('series_uid') and saved.get('sop_uid')
                and ct.series_instance_uid == saved['series_uid']
                and ct.sop_instance_uid == saved['sop_uid']):
            return number
        return None
    if saved.get('source') in ('mock', 'uploaded_png'):
        expected = saved.get('image_sha256')
        return number if expected and expected == png_hash_at(number) else None
    return None
