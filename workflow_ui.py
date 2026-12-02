"""D 담당: 배정·검토 상태 및 이력 UI."""
import streamlit as st

import auth_ui
from permissions import REGISTER, REVIEW, can
from workflow_store import WAITING, WorkflowError, make_workflow_repository


@st.cache_resource(show_spinner=False)
def repository():
    return make_workflow_repository()


def visible_cases(user, cases):
    try:
        return repository().visible_cases(user, cases)
    except Exception:
        st.error('케이스 접근 권한을 확인하지 못했습니다. 다시 조회해 주세요. / Could not verify case access.')
        st.button('다시 조회 / Retry', key='d_workflow_retry')
        st.stop()


def reviewer_picker(user, lang, key, current=None):
    try:
        choices = repository().reviewers(user)
    except Exception:
        st.error('검토자 목록 조회 실패 / Could not load reviewers.')
        return None
    if not choices:
        st.warning('활성 검토자가 없습니다. / No active reviewer.')
        return None
    options = [None] + choices
    return st.selectbox('검토 담당자 (UID)' if lang == 'ko' else 'Assigned reviewer (UID)',
                        options, index=options.index(current) if current in options else 0,
                        format_func=lambda x: x or ('선택하세요' if lang == 'ko' else 'Select reviewer'), key=key)


def render_assignment(user, case, lang):
    case_id = case['case_id']
    assigned = case.get('assignee_uid')
    st.caption(('검토 담당자: ' if lang == 'ko' else 'Assigned reviewer: ') + (assigned or ('미배정' if lang == 'ko' else 'Unassigned')))
    if not can(user, REGISTER) or case.get('review_status') != WAITING:
        return
    with st.popover('검토 담당자 배정' if lang == 'ko' else 'Assign reviewer'):
        chosen = reviewer_picker(user, lang, f'd_assign_{case_id}', assigned)
        if st.button('배정 저장' if lang == 'ko' else 'Save assignment', key=f'd_assign_save_{case_id}', disabled=not chosen):
            actor = auth_ui.require_permission(REGISTER)
            if actor is not None:
                try:
                    repository().assign(actor, case_id, chosen)
                except Exception:
                    st.error('배정을 확인하지 못했습니다. 다시 조회해 주세요. / Assignment not confirmed.')
                else:
                    st.rerun()


def set_review_status(case_id, status):
    actor = auth_ui.require_permission(REVIEW)
    if actor is None:
        return
    try:
        repository().transition(actor, case_id, status)
    except Exception:
        st.session_state['d_workflow_error'] = '검토 상태 변경을 확인하지 못했습니다. 현재 상태를 확인해 주세요. / Status change not confirmed.'


def render_history(user, case_id, lang):
    from i18n import label_status
    with st.expander('검토 상태 및 배정 이력' if lang == 'ko' else 'Review and assignment history'):
        try:
            events = repository().history(user, case_id)
        except Exception:
            st.error('이력 조회 실패 / Could not load history.')
            return
        if not events:
            st.caption('기록이 없습니다.' if lang == 'ko' else 'No history.')
        for event in reversed(events):
            if event.get('event') == 'status':
                text = f"{label_status(event['from_status'], lang)} → {label_status(event['to_status'], lang)}"
            else:
                text = ('담당자 배정: ' if lang == 'ko' else 'Assigned: ') + str(event.get('assignee_uid') or '')
            st.text(text)
            st.caption(f"{event.get('author_uid', '')} · {event.get('created_at', '')}")
