"""D 담당: 케이스 요약 리포트 조회 및 작성 UI."""
import streamlit as st

import auth_ui
from permissions import REVIEW, can
from report_store import make_report_repository, measurement_snapshot
from user_display import EmailDirectory
from workflow_store import IN_PROGRESS, report_ready


@st.cache_resource(show_spinner=False)
def repository():
    return make_report_repository()


def load_report(user, case_id):
    """None은 미작성, False는 조회 실패로 구분한다."""
    try:
        return repository().get_report(user, case_id)
    except Exception:
        return False


def is_ready(report, user, case_id, revision=0):
    return report_ready(report, user, case_id, revision)


def render_report(user, case_id, status, report, areas_cm2, volume_ml,
                  total_slices, series_uid, notes, lang, revision=0):
    def loc(ko, en):
        return ko if lang == 'ko' else en

    def metric(value, unit=''):
        return f'{value:.2f} {unit}'.strip() if isinstance(value, (int, float)) else '—'

    with st.container(border=True, key='card_review_report'):
        st.subheader(loc('검토 요약 리포트', 'Review summary report'))
        if report is False:
            st.error(loc('리포트를 조회하지 못했습니다. 다시 조회해 주세요.', 'Could not load report. Please refresh.'))
            st.button(loc('다시 조회', 'Retry'), key=f'd_report_retry_{case_id}')
            return
        current = measurement_snapshot(areas_cm2, volume_ml, total_slices, series_uid)
        saved = report if isinstance(report, dict) else None
        metrics = saved.get('measurement', {}) if saved else current
        if not isinstance(metrics, dict):
            metrics = {}
        count = saved.get('note_count') if saved else (len(notes) if notes is not None else None)
        st.caption(loc('저장 당시 측정 결과' if saved else '현재 측정 결과', 'Saved measurement snapshot' if saved else 'Current measurements'))
        a, b, c, d = st.columns(4)
        a.metric(loc('최대 종양 면적', 'Max tumor area'), metric(metrics.get('max_tumor_area_cm2'), 'cm²'))
        b.metric(loc('전체 종양 부피', 'Tumor volume'), metric(metrics.get('tumor_volume_ml'), 'mL'))
        peak = metrics.get('max_area_slice')
        c.metric(loc('최대 면적 단면', 'Peak slice'), f'{peak} / {metrics.get("slice_count", "—")}' if peak is not None else '—')
        d.metric(loc('검토 메모', 'Review notes'), count if isinstance(count, int) else '—')
        if saved:
            author = EmailDirectory().label(saved.get('author_uid'), lang, recorded_email=saved.get('author_email'))
            stamp = saved.get('updated_at')
            st.caption(f'{author} · {stamp or ""}')
            st.text(saved.get('text', ''))
        else:
            st.info(loc('저장된 요약 리포트가 없습니다.', 'No saved summary report.'))
        if not can(user, REVIEW) or status != IN_PROGRESS:
            return
        if saved and saved.get('review_revision', 0) != revision:
            st.info(loc('이전 검토 리포트입니다. 재검토 후 다시 저장해야 완료할 수 있습니다.', 'Previous review report. Save it again after re-review to complete.'))
        st.caption(loc('저장하면 현재 측정 결과와 메모 개수를 함께 기록합니다. 미측정 항목은 —로 표시합니다.', 'Saving records current measurements and note count. Unavailable measurements are shown as —.'))
        with st.form(f'd_report_form_{case_id}'):
            text = st.text_area(loc('종합 검토 소견', 'Overall review findings'), value=saved.get('text', '') if saved else '', max_chars=4000, key=f'd_report_text_{case_id}')
            submit = st.form_submit_button(loc('요약 리포트 저장', 'Save summary report'), type='primary')
        if submit:
            actor = auth_ui.require_permission(REVIEW)
            if actor is not None:
                if not text.strip():
                    st.warning(loc('종합 검토 소견을 입력해 주세요.', 'Enter overall review findings.'))
                    return
                try:
                    repository().save_report(actor, case_id, text, areas_cm2, volume_ml, total_slices, series_uid)
                except Exception:
                    st.error(loc('저장을 확인하지 못했습니다. 입력 내용은 유지됩니다. 다시 조회해 주세요.', 'Save could not be confirmed. Your draft is retained. Refresh before retrying.'))
                else:
                    st.rerun()
