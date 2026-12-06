"""Save an actual result, then browse persisted processing snapshots."""
from io import BytesIO

from PIL import Image
import streamlit as st

from connected_components import component_color
import auth_ui
import case_ui
import workflow_ui
from i18n import label_method, t
from permissions import REVIEW, can
from processing_store import METHODS, ProcessingRepository
from user_display import EmailDirectory
from workflow_store import IN_PROGRESS


def repository():
    _, storage, error = case_ui._connect()
    if error:
        raise RuntimeError(error)
    return ProcessingRepository(workflow_ui.repository(), storage)


def render_component_areas(regions, lang):
    rows = []
    for region in regions:
        color = "#%02x%02x%02x" % component_color(region.label)
        name = t("cc_region", lang, number=region.label)
        area = (f"{region.area_mm2:,.2f} mm²" if region.area_mm2 is not None
                else t("mask_pixel_count", lang, count=region.pixel_count))
        rows.append(
            f'<li style="--region-color:{color}"><span class="cc-region-name">'
            f'<i aria-hidden="true"></i>{name}</span><strong>{area}</strong></li>'
        )
    st.html(f'<ul class="cc-regions" aria-label="{t("cc_areas", lang)}">{"".join(rows)}</ul>')


def render_save(user, case, status, ct_slice, slice_number, method, parameters,
                original_bytes, result, lang):
    ko = lang == 'ko'
    if case.get('source') != 'stored' or not can(user, REVIEW) or status != IN_PROGRESS:
        return
    key = f"d_processing_save_{case['case_id']}"
    if st.button('영상처리 결과 저장' if ko else 'Save processing result', key=key,
                 disabled=result is None or ct_slice is None):
        actor = auth_ui.require_permission(REVIEW)
        if actor is None or result is None or ct_slice is None:
            return
        try:
            buffer = BytesIO()
            image = result if isinstance(result, Image.Image) else Image.fromarray(result)
            image.save(buffer, format='PNG')
            repository().save(actor, case['case_id'], case.get('storage_ref'), slice_number,
                              ct_slice.series_instance_uid, ct_slice.sop_instance_uid,
                              method, parameters, original_bytes, buffer.getvalue())
        except Exception as error:
            st.error(('저장을 확인하지 못했습니다. 이력을 확인해 주세요. ' if ko else 'Save not confirmed. Check history. ') + str(error))
        else:
            st.success('영상처리 결과를 저장했습니다.' if ko else 'Processing result saved.')


def render_history(user, case, lang):
    if case.get('source') != 'stored':
        return
    ko = lang == 'ko'
    case_id = case['case_id']
    with st.expander('영상처리 이력' if ko else 'Processing history'):
        try:
            repo = repository()
            rows = repo.history(user, case_id)
        except Exception:
            st.error('영상처리 이력을 조회하지 못했습니다.' if ko else 'Could not load processing history.')
            return
        if not rows:
            st.caption('저장된 영상처리 결과가 없습니다.' if ko else 'No saved processing results.')
            return
        by_id = {row['record_id']: row for row in rows}
        names = {code: name for name, code in METHODS.items()}
        def label(row):
            method = label_method(names.get(row.get('algorithm'), row.get('algorithm', '—')), lang)
            number = row.get('slice_number', '—')
            return f"{method} · {number} {'번 단면' if ko else 'slice'} · {row.get('created_at', '')}"
        selected = st.selectbox('저장 기록' if ko else 'Saved record', list(by_id),
                                format_func=lambda rid: label(by_id[rid]), key=f'd_processing_history_{case_id}')
        row = by_id[selected]
        author = EmailDirectory().label(row.get('author_uid'), lang, recorded_email=row.get('author_email'))
        st.caption(f"{author} · {'검토 차수' if ko else 'Review revision'} {row.get('review_revision', 0)}")
        st.json(row.get('parameters', {}), expanded=True)
        try:
            original, result = repo.images(user, case_id, selected)
        except Exception:
            st.warning('저장된 영상이 없거나 현재 서버에서 열 수 없습니다.' if ko else 'Saved images unavailable on this server.')
            return
        left, right = st.columns(2)
        left.image(original, caption='원본' if ko else 'Original', width='stretch')
        right.image(result, caption='처리 결과' if ko else 'Processed', width='stretch')
