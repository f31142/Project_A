"""D 담당: 배정·검토 상태 및 이력 UI."""
import streamlit as st

import auth_ui
from permissions import REGISTER, REVIEW, can
from workflow_store import WAITING, WorkflowError, make_workflow_repository
from user_display import EmailDirectory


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


def reviewer_picker(user, lang, key, current=None, directory=None):
    try:
        choices = repository().reviewers(user)
    except Exception:
        st.error('검토자 목록 조회 실패 / Could not load reviewers.')
        return None
    if not choices:
        st.warning('활성 검토자가 없습니다. / No active reviewer.')
        return None
    directory = directory if directory is not None else EmailDirectory()
    labels = directory.reviewer_options(choices)
    if len(labels) != len(choices):
        st.warning('일부 검토자의 이메일을 조회하지 못했습니다. / Some reviewer emails could not be loaded.')
    if not labels:
        return None
    options = [None] + list(labels)
    # 화면에는 이메일을 표시하되 반환값은 기존과 동일한 UID다.
    return st.selectbox('검토 담당자' if lang == 'ko' else 'Assigned reviewer',
                        options, index=options.index(current) if current in options else 0,
                        format_func=lambda x: labels[x] if x is not None else ('선택하세요' if lang == 'ko' else 'Select reviewer'), key=key)


def render_assignment(user, case, lang):
    case_id = case['case_id']
    directory = EmailDirectory()
    # 이미 접근 권한이 확인된 케이스만 조회한다. 등록자와 검토자를 이메일로 표시한다.
    try:
        _, details, _ = repository().require_case(user, case_id)
    except Exception:
        st.warning('담당자 정보를 확인하지 못했습니다. / Could not verify assignment details.')
        return
    assigned = details.get('assignee_uid')
    if details.get('created_by'):
        st.caption(('등록자: ' if lang == 'ko' else 'Registrar: ') + directory.label(details['created_by'], lang))
    st.caption(('검토 담당자: ' if lang == 'ko' else 'Assigned reviewer: ') +
               (directory.label(assigned, lang) if assigned else ('미배정' if lang == 'ko' else 'Unassigned')))
    if not can(user, REGISTER) or details.get('review_status', WAITING) != WAITING:
        return
    with st.popover('검토 담당자 배정' if lang == 'ko' else 'Assign reviewer'):
        chosen = reviewer_picker(user, lang, f'd_assign_{case_id}', assigned, directory)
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


def reopen_review(case_id):
    actor = auth_ui.require_permission(REVIEW)
    if actor is None:
        return
    try:
        repository().reopen(actor, case_id)
    except Exception:
        st.session_state['d_workflow_error'] = '검토 완료 취소를 확인하지 못했습니다. 현재 상태를 확인해 주세요. / Reopen not confirmed.'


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
        directory = EmailDirectory()
        for event in reversed(events):
            if event.get('event') == 'status':
                text = f"{label_status(event['from_status'], lang)} → {label_status(event['to_status'], lang)}"
                if event.get('action') == 'reopen':
                    text += ' (검토 완료 취소)' if lang == 'ko' else ' (Reopened)'
            else:
                text = ('담당자 배정: ' if lang == 'ko' else 'Assigned: ') + directory.label(event.get('assignee_uid'), lang)
            st.text(text)
            author = directory.label(event.get('author_uid'), lang, recorded_email=event.get('author_email'))
            st.caption(f"{author} · {event.get('created_at', '')}")
