"""Registrar-only permanent deletion controls."""
import streamlit as st

import auth_ui
import case_ui
import workflow_ui
from case_delete import delete_case, upload_path
from permissions import REGISTER, can


def render_delete(user, case, lang):
    if not can(user, REGISTER) or case.get('source') != 'stored':
        return
    ko = lang == 'ko'
    case_id = case['case_id']
    image_ref = case.get('storage_ref')
    pending = bool(case.get('deletion_pending'))
    repo, storage, _ = case_ui._connect()
    if repo is None or not repo.is_persistent:
        return
    try:
        folder = upload_path(storage, case_id, image_ref)
        if not pending and not folder.is_dir():
            st.caption('이 서버에 원본 파일이 없어 삭제할 수 없습니다.' if ko else 'Files are not on this server; deletion unavailable.')
            return
    except Exception:
        st.warning('저장 경로를 확인할 수 없어 삭제할 수 없습니다.' if ko else 'Unsafe or unavailable storage path.')
        return
    if pending:
        st.warning('삭제가 진행 중이거나 중단되었습니다. 원래 등록한 서버에서 삭제를 재시도하세요.' if ko else 'Deletion pending. Retry on the original storage server.')
    with st.popover('삭제 재시도' if pending and ko else 'Retry deletion' if pending else '케이스 삭제' if ko else 'Delete case', icon=':material/delete:'):
        st.warning('CT·SEG 및 검토 메모, 리포트, 이력을 영구 삭제합니다. 복구할 수 없습니다.' if ko else 'Permanently deletes CT, SEG and review records. This cannot be undone.')
        confirmation = st.text_input(f'케이스 ID {case_id}를 입력하세요.' if ko else f'Type case ID {case_id} to confirm.', key=f'd_delete_confirm_{image_ref}')
        if st.button('영구 삭제' if ko else 'Delete permanently', type='primary', disabled=confirmation != case_id, key=f'd_delete_{image_ref}'):
            actor = auth_ui.require_permission(REGISTER)
            if actor is None:
                return
            try:
                with st.spinner('삭제 중...' if ko else 'Deleting...'):
                    delete_case(workflow_ui.repository(), storage, actor, case_id, image_ref)
            except Exception as error:
                # Refresh the authoritative marker even when a network response was lost.
                repo.invalidate_cache()
                st.session_state['d_delete_result'] = ('error', str(error))
            else:
                repo.invalidate_cache()
                st.session_state.pop('viewer_case_id', None)
                st.session_state.pop('selected_case_id', None)
                st.session_state['d_delete_result'] = ('success', case_id)
            st.rerun()


def render_result(lang):
    result = st.session_state.pop('d_delete_result', None)
    if not result:
        return
    kind, detail = result
    if kind == 'success':
        st.success(f'{detail} 케이스를 삭제했습니다.' if lang == 'ko' else f'Deleted {detail}.')
    else:
        st.error(('삭제를 완료하지 못했습니다. 상태를 확인하고 원래 서버에서 재시도하세요. ' if lang == 'ko' else 'Deletion not confirmed. Check state and retry on the original server. ') + detail)
