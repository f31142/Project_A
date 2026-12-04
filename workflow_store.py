"""D 담당: 케이스 배정, 접근 범위 및 검토 상태 이력의 영구 저장."""
from uuid import uuid4

from permissions import REGISTER, REVIEW, VIEW, can

WAITING = '검토 대기'
IN_PROGRESS = '검토 중'
DONE = '검토 완료'
NEXT_STATUS = {WAITING: IN_PROGRESS, IN_PROGRESS: DONE}
DEMO_IDS = frozenset({'HCC_004', 'demo:HCC_001'})


class WorkflowError(Exception):
    pass


def report_ready(report, user, case_id, revision=0):
    # Legacy reports and cases without a revision belong to the initial review.
    return (isinstance(report, dict) and report.get('case_id') == case_id
            and report.get('author_uid') == user.uid and report.get('author_role') == 'reviewer'
            and report.get('review_revision', 0) == revision
            and isinstance(report.get('text'), str) and bool(report['text'].strip()))


def _valid_id(value):
    return isinstance(value, str) and bool(value) and '/' not in value and value not in ('.', '..')


def _read(ref, transaction=None):
    snapshot = ref.get(transaction=transaction, timeout=10) if transaction is not None else ref.get(timeout=10)
    return snapshot.to_dict() if snapshot.exists else None


def _active_reviewer(data):
    return isinstance(data, dict) and data.get('active') is True and data.get('role') == 'reviewer'


def _transaction(db, operation):
    from google.cloud.firestore import transactional
    return transactional(operation)(db.transaction())


class WorkflowRepository:
    def __init__(self, db, timestamp, run_transaction=_transaction):
        self.db = db
        self.timestamp = timestamp
        self.run_transaction = run_transaction

    def transaction(self, operation):
        return self.run_transaction(self.db, operation)

    def _case(self, case_id, transaction=None):
        if not _valid_id(case_id):
            raise WorkflowError('Invalid case ID.')
        ref = self.db.collection('cases').document(case_id)
        data = _read(ref, transaction)
        if data is not None:
            return ref, data, True
        if case_id not in DEMO_IDS:
            raise WorkflowError('Case not found.')
        ref = self.db.collection('demo_review_workflows').document(case_id)
        return ref, _read(ref, transaction) or {}, False

    def _actor(self, user, permission, transaction=None):
        if not can(user, permission) or not _valid_id(user.uid):
            raise WorkflowError('Permission denied.')
        data = _read(self.db.collection('users').document(user.uid), transaction)
        if not isinstance(data, dict) or data.get('active') is not True or data.get('role') != user.role:
            raise WorkflowError('Account permission changed.')

    def _scope(self, user, data):
        if can(user, REGISTER):
            return True
        return can(user, REVIEW) and data.get('assignee_uid') == user.uid

    def require_case(self, user, case_id, permission=VIEW, transaction=None):
        self._actor(user, permission, transaction)
        ref, data, stored = self._case(case_id, transaction)
        if data.get('deletion_token'):
            raise WorkflowError('Case deletion is pending.')
        if not self._scope(user, data):
            raise WorkflowError('Case is not assigned to this reviewer.')
        return ref, data, stored

    def visible_cases(self, user, cases):
        """Read authoritative state before rendering thumbnails or opening a viewer."""
        self._actor(user, VIEW)
        visible = {}
        for case_id, case in cases.items():
            try:
                _, data, stored = self._case(case_id)
            except WorkflowError:
                continue
            # A stale cache must not display a demo in place of a real case (or vice versa).
            if stored != (case.get('source') == 'stored'):
                continue
            if data.get('deletion_token'):
                if can(user, REGISTER):
                    visible[case_id] = dict(case, deletion_pending=True)
                continue
            if self._scope(user, data):
                visible[case_id] = dict(case, assignee_uid=data.get('assignee_uid'),
                                        review_status=data.get('review_status', WAITING),
                                        review_revision=data.get('review_revision', 0))
        return visible

    def reviewers(self, user):
        self._actor(user, REGISTER)
        return sorted(s.id for s in self.db.collection('users').stream(timeout=10)
                      if _active_reviewer(s.to_dict()))

    def validate_reviewer(self, user, uid, transaction=None):
        self._actor(user, REGISTER, transaction)
        if not _valid_id(uid) or not _active_reviewer(_read(self.db.collection('users').document(uid), transaction)):
            raise WorkflowError('Select an active reviewer.')

    def _event(self, transaction, ref, case_id, user, kind, **fields):
        transaction.create(ref.collection('review_history').document(uuid4().hex), {
            'case_id': case_id, 'event': kind, 'author_uid': user.uid,
            'author_role': user.role, 'created_at': self.timestamp, **fields,
        })

    def assign(self, user, case_id, uid):
        def operation(transaction):
            self.validate_reviewer(user, uid, transaction)
            ref, data, stored = self._case(case_id, transaction)
            if data.get('deletion_token'):
                raise WorkflowError('Case deletion is pending.')
            status = data.get('review_status', WAITING)
            if status != WAITING:
                raise WorkflowError('Assignment can change only while review is waiting.')
            previous = data.get('assignee_uid')
            if previous == uid:
                return
            patch = {'assignee_uid': uid, 'assigned_by': user.uid,
                     'assigned_at': self.timestamp}
            if stored:
                transaction.update(ref, patch)
            else:
                transaction.set(ref, dict(patch, case_id=case_id, review_status=status), merge=True)
            self._event(transaction, ref, case_id, user, 'assignment',
                        previous_assignee_uid=previous, assignee_uid=uid)
        return self.transaction(operation)

    def transition(self, user, case_id, target):
        def operation(transaction):
            ref, data, _ = self.require_case(user, case_id, REVIEW, transaction)
            previous = data.get('review_status', WAITING)
            if NEXT_STATUS.get(previous) != target:
                raise WorkflowError('Review status changed or transition is not allowed.')
            if target == DONE:
                report = _read(ref.collection('review_reports').document('summary'), transaction)
                if not report_ready(report, user, case_id, data.get('review_revision', 0)):
                    raise WorkflowError('Save the summary report before completing review.')
            transaction.update(ref, {'review_status': target, 'review_updated_by': user.uid,
                                     'review_updated_at': self.timestamp})
            self._event(transaction, ref, case_id, user, 'status', from_status=previous,
                        to_status=target, assignee_uid=data.get('assignee_uid'))
        return self.transaction(operation)

    def reopen(self, user, case_id):
        """Explicitly cancel completion; do not let an old Start button reopen a case."""
        def operation(transaction):
            ref, data, _ = self.require_case(user, case_id, REVIEW, transaction)
            if data.get('review_status') != DONE:
                raise WorkflowError('Only a completed review can be reopened.')
            revision = data.get('review_revision', 0)
            if type(revision) is not int or revision < 0:
                raise WorkflowError('Invalid review revision.')
            reports = ref.collection('review_reports')
            previous = _read(reports.document('summary'), transaction)
            # Preserve the completed report before the next review overwrites summary.
            if previous is not None:
                transaction.create(reports.document(f'revision_{revision}'), previous)
            transaction.update(ref, {'review_status': IN_PROGRESS,
                                     'review_revision': revision + 1,
                                     'review_updated_by': user.uid,
                                     'review_updated_at': self.timestamp})
            self._event(transaction, ref, case_id, user, 'status', from_status=DONE,
                        to_status=IN_PROGRESS, assignee_uid=data.get('assignee_uid'),
                        review_revision=revision + 1, action='reopen')
        return self.transaction(operation)

    def history(self, user, case_id):
        ref, _, _ = self.require_case(user, case_id)
        return [s.to_dict() for s in ref.collection('review_history').order_by('created_at').stream(timeout=10)]


def make_workflow_repository():
    import firebase_admin
    from firebase_admin import firestore
    return WorkflowRepository(firestore.client(firebase_admin.get_app('case_store')), firestore.SERVER_TIMESTAMP)
