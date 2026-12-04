"""D 담당: 케이스 단위 검토 요약 및 측정 결과의 스냅샷 저장."""
from math import isfinite
from numbers import Real

from permissions import REVIEW, VIEW
from workflow_store import IN_PROGRESS, WorkflowError, make_workflow_repository, _read


class ReportError(Exception):
    pass


def _number(value):
    if isinstance(value, Real) and not isinstance(value, bool):
        result = float(value)
        if isfinite(result) and result >= 0:
            return result
    return None


def measurement_snapshot(areas_cm2, volume_ml, total_slices, series_uid=None):
    """이미 정합 검증된 CT/SEG의 측정 결과. 미측정값은 0 대신 None."""
    if type(total_slices) is not int or total_slices < 1:
        raise ReportError('Invalid slice count.')
    areas = {}
    for number, value in areas_cm2.items():
        area = _number(value)
        if type(number) is int and 1 <= number <= total_slices and area is not None and area > 0:
            areas[number] = area
    peak = min(areas, key=lambda n: (-areas[n], n)) if areas else None
    return {
        'max_tumor_area_cm2': areas.get(peak),
        'max_area_slice': peak,
        'tumor_volume_ml': _number(volume_ml) if peak is not None else None,
        'slice_count': total_slices,
        'series_uid': series_uid if isinstance(series_uid, str) and series_uid else None,
    }


class ReportRepository:
    def __init__(self, workflow):
        self.workflow = workflow

    def get_report(self, user, case_id):
        ref, _, _ = self.workflow.require_case(user, case_id, VIEW)
        return _read(ref.collection('review_reports').document('summary'))

    def save_report(self, user, case_id, text, areas_cm2, volume_ml, total_slices, series_uid=None):
        if not isinstance(text, str) or not text.strip() or len(text.strip()) > 4000:
            raise ReportError('Summary must contain 1–4000 characters.')
        metrics = measurement_snapshot(areas_cm2, volume_ml, total_slices, series_uid)

        def operation(tx):
            ref, case, _ = self.workflow.require_case(user, case_id, REVIEW, tx)
            if case.get('review_status') != IN_PROGRESS:
                raise ReportError('Report can be saved only during review.')
            if case.get('series_uid') and case['series_uid'] != metrics['series_uid']:
                raise ReportError('CT series does not match the registered case.')
            report_ref = ref.collection('review_reports').document('summary')
            previous = _read(report_ref, tx)
            notes_ref = self.workflow.db.collection('cases').document(case_id).collection('review_notes')
            note_count = sum(1 for _ in notes_ref.stream(transaction=tx, timeout=10))
            data = {
                'case_id': case_id, 'text': text.strip(), 'measurement': metrics,
                'note_count': note_count, 'author_uid': user.uid,
                'review_revision': case.get('review_revision', 0),
                'author_email': user.email, 'author_role': user.role,
                'created_at': previous.get('created_at', self.workflow.timestamp) if previous else self.workflow.timestamp,
                'updated_at': self.workflow.timestamp,
            }
            tx.set(report_ref, data)
        try:
            self.workflow.transaction(operation)
        except WorkflowError as exc:
            raise ReportError(str(exc)) from None


def make_report_repository():
    return ReportRepository(make_workflow_repository())
