"""D 담당: 기존 검토 메모 카드의 입력·조회 및 측정 근거 표시."""
from hashlib import sha256
from html import escape

import streamlit as st

import auth_ui
from i18n import LANG_KO, t
from permissions import REVIEW, VIEW, can
from review_store import ReviewStoreError, make_review_repository, measurement_slice
from user_display import EmailDirectory
from workflow_store import IN_PROGRESS


@st.cache_resource(show_spinner=False)
def _repository():
    return make_review_repository()


def render_review_notes(user, case_id, slice_number, slice_key, total_slices,
                        heading_html, render_measurement, dicom_slices,
                        uploaded_slices, case_images, mock_dir, lang, *, review_status):
    """메모 카드 렌더링, 저장 및 최신 기록 조회. 반환 목록은 오래된 순."""
    ko = lang == LANG_KO
    can_write = can(user, REVIEW) and review_status == IN_PROGRESS
    def local(korean, english):
        return korean if ko else english

    def png_hash_at(number):
        data = uploaded_slices.get(number)
        if data is None and number in case_images:
            try:
                data = (mock_dir / case_images[number]).read_bytes()
            except OSError:
                return None
        return sha256(data).hexdigest() if data is not None else None

    draft_key = f'd_note_text_{case_id}'
    clear_key = f'd_note_saved_{case_id}'
    if st.session_state.pop(clear_key, False):
        st.session_state.pop(draft_key, None)
        saved_message = True
    else:
        saved_message = False
    notes = None
    try:
        repo = _repository()
        notes = repo.list_notes(user, case_id)
    except Exception:
        repo = None

    with st.container(border=True, key='card_memo', gap='medium'):
        with st.container(horizontal=True, vertical_alignment='center'):
            st.html(heading_html, width='stretch')
            if notes is not None:
                st.html(f'<span class="memo-count-pill">{escape(t("memo_count", lang, count=len(notes)))}</span>', width='content')
                st.button(local('새로고침', 'Refresh'), key=f'd_note_refresh_{case_id}')
        if saved_message:
            st.success(t('memo_saved', lang))
        if repo is None:
            st.error(local('Firestore 검토 기록을 조회하지 못했습니다. 다시 시도해 주세요.', 'Could not load Firestore review notes. Try again.'))
            if st.button(local('다시 조회', 'Retry'), key=f'd_note_retry_{case_id}'):
                st.rerun()
            return None

        compose_column, notes_column = st.columns(2, gap='large')
        with compose_column:
            selected = st.session_state.get('review_measurements', {}).get(case_id)
            target = selected['slice_number'] if selected is not None else slice_number
            st.html('<div class="memo-head">'
                    f'<span class="caption">{escape(t("memo_content_label", lang))}</span>'
                    f'<span class="slice-tag">{escape(t("memo_slice_tag", lang, slice_number=target))}</span></div>')
            if selected is not None and can_write:
                st.caption(local(f'선택한 {target}번 단면의 측정값을 함께 저장합니다.', f'The selected measurement from slice #{target} will be saved.'))
                if st.button(local('측정값 선택 해제', 'Clear selected measurement'), key=f'd_clear_measurement_{case_id}'):
                    st.session_state.get('review_measurements', {}).pop(case_id, None)
                    st.rerun()
            if can_write:
                with st.form(f'review_note_{case_id}', clear_on_submit=False, border=False):
                    note = st.text_area(t('memo_content_label', lang), key=draft_key,
                                        placeholder=t('memo_placeholder', lang), height=104,
                                        label_visibility='collapsed', max_chars=4000)
                    submitted = st.form_submit_button(t('memo_submit', lang), type='primary')
                if submitted:
                    author = auth_ui.require_permission(REVIEW)
                    if author is not None:
                        if not note.strip():
                            st.warning(t('memo_empty_warning', lang))
                        else:
                            try:
                                repo.save_note(author, case_id, slice_number, note, selected)
                            except ReviewStoreError:
                                st.error(local('저장을 확인하지 못했습니다. 입력 내용은 유지됩니다. 목록을 확인한 후 다시 시도해 주세요.', 'Save could not be confirmed. Your draft is retained. Check the list before retrying.'))
                            else:
                                st.session_state[clear_key] = True
                                st.rerun()
            elif can(user, REVIEW):
                st.caption(local('검토 중인 상태에서만 메모를 작성할 수 있습니다. 기존 기록은 조회할 수 있습니다.',
                                 'Notes can be written only during review. Existing notes remain available.'))
            else:
                st.caption(local('등록자는 검토 기록을 조회할 수 있습니다.', 'Registrars can read review records.'))

        with notes_column:
            if not notes:
                st.html('<div class="empty">'
                        f'<span class="empty-title">{escape(t("memo_empty_title", lang))}</span>'
                        f'<span class="empty-desc">{escape(t("memo_empty_desc", lang))}</span></div>')
            else:
                st.caption(t('memo_order_caption', lang))
                directory = EmailDirectory()
                for saved in reversed(notes):
                    number = saved['slice_number']
                    with st.container(border=True):
                        st.markdown(f'**{t("memo_slice_badge", lang, slice_number=number)}**')
                        st.text(saved['text'])
                        timestamp = saved.get('created_at')
                        time_text = timestamp.isoformat(timespec='seconds') if hasattr(timestamp, 'isoformat') else str(timestamp or '')
                        author = directory.label(saved.get("author_uid"), lang, recorded_email=saved.get("author_email"))
                        st.caption(f"{author} · {time_text}")
                        measurement = saved.get('measurement')
                        if measurement is not None:
                            with st.expander(t('saved_measurement_expander', lang, slice_number=number)):
                                render_measurement(measurement, lang=lang)
                        target_number = measurement_slice(saved, total_slices, dicom_slices, png_hash_at)
                        if target_number is not None:
                            def jump(target=target_number):
                                st.session_state[slice_key] = target
                            st.button(local(f'{target_number}번 단면으로 이동', f'Go to slice #{target_number}'),
                                      key=f'd_jump_{case_id}_{saved["note_id"]}', on_click=jump)
                        elif measurement is not None:
                            st.caption(local('현재 영상에서 저장된 측정 근거를 확인할 수 없습니다.', 'The saved image reference is unavailable in this viewer.'))
    return notes
