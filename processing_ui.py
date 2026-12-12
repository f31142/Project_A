"""Save an actual result, then browse persisted processing snapshots."""
from datetime import datetime, timedelta, timezone
from html import escape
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


# Stored keys remain unchanged; these labels are presentation-only.
_HISTORY_SETTINGS = (
    ("factor", "밝기 배율", "Brightness factor", "factor"),
    ("clip_limit", "대비 제한값", "Clip limit", ""),
    ("tile_size", "타일 격자", "Tile grid", "grid"),
    ("hu_based", "HU 기준 사용", "HU-based processing", "use"),
    ("d", "필터 지름", "Filter diameter", "px"),
    ("sigma_space_px", "공간 표준편차", "Spatial sigma", "px"),
    ("sigma_hu", "HU 차이 허용 정도", "Intensity sigma", "HU"),
    ("low_threshold", "낮은 임계값", "Low threshold", ""),
    ("high_threshold", "높은 임계값", "High threshold", ""),
    ("show_canny", "Canny 경계", "Canny edges", "visible"),
    ("show_seg", "SEG 윤곽", "SEG contour", "visible"),
    ("roi_x0", "ROI x 시작 (포함)", "ROI x start (inclusive)", "px"),
    ("roi_x1", "ROI x 끝 (미포함)", "ROI x end (exclusive)", "px"),
    ("roi_y0", "ROI y 시작 (포함)", "ROI y start (inclusive)", "px"),
    ("roi_y1", "ROI y 끝 (미포함)", "ROI y end (exclusive)", "px"),
    ("connectivity", "픽셀 연결 기준", "Pixel connectivity", "connectivity"),
)


def format_history_time(value):
    """Show the same stored timestamp in Korean time without changing Firestore."""
    if value is None or value == "":
        return "—"
    original = str(value)
    try:
        stamp = value if isinstance(value, datetime) else datetime.fromisoformat(original.replace("Z", "+00:00"))
    except (ValueError, TypeError, OverflowError):
        return original
    if stamp.tzinfo is None:
        return original  # Do not invent the timezone of a legacy value.
    try:
        return stamp.astimezone(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M:%S KST")
    except (ValueError, OverflowError):
        return original


def format_review_round(revision, lang):
    if type(revision) is not int or revision < 0:
        return "검토 차수 미상" if lang == "ko" else "Review round unavailable"
    return f"{revision + 1}차 검토" if lang == "ko" else f"Review round {revision + 1}"


def history_parameter_items(parameters, lang):
    """Return readable labels/values for every stored parameter, with no mutation."""
    if not isinstance(parameters, dict):
        return []
    ko = lang == "ko"

    def number(value):
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return str(value)

    def display(value, kind):
        if type(value) is bool:
            if kind == "visible":
                return ("표시" if value else "숨김") if ko else ("Shown" if value else "Hidden")
            return ("사용" if value else "미사용") if ko else ("Yes" if value else "No")
        n = number(value)
        if kind == "factor":
            return f"×{n}"
        if kind == "grid":
            return f"{n} × {n}"
        if kind == "connectivity":
            if value == 8:
                return "8방향 (대각선 포함)" if ko else "8-neighbor (including diagonals)"
            if value == 4:
                return "4방향 (상하좌우)" if ko else "4-neighbor (orthogonal)"
        return f"{n} {kind}" if kind in ("px", "HU") else n

    rows = []
    known = set()
    for key, korean, english, kind in _HISTORY_SETTINGS:
        if key in parameters:
            rows.append((korean if ko else english, display(parameters[key], kind)))
            known.add(key)
    for key, value in parameters.items():
        if key not in known:
            rows.append((str(key), display(value, "")))
    return rows


def render_history_settings(parameters, lang):
    rows = history_parameter_items(parameters, lang)
    ko = lang == "ko"
    label = "저장된 처리 설정" if ko else "Saved processing settings"
    st.caption(label)
    if not rows:
        st.caption("저장된 설정값이 없습니다." if ko else "No saved parameters.")
        return
    items = "".join(
        f'<div class="processing-history-setting"><span>{escape(name)}</span><strong>{escape(value)}</strong></div>'
        for name, value in rows
    )
    st.html(
        f'<div class="processing-history-settings" role="group" aria-label="{escape(label)}">{items}</div>'
    )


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
            slice_label = f"{number}번 단면" if ko else f"Slice {number}"
            return f"{method} · {slice_label} · {format_history_time(row.get('created_at'))}"
        selected = st.selectbox('저장 기록' if ko else 'Saved record', list(by_id),
                                format_func=lambda rid: label(by_id[rid]), key=f'd_processing_history_{case_id}')
        row = by_id[selected]
        author = EmailDirectory().label(row.get('author_uid'), lang, recorded_email=row.get('author_email'))
        st.caption(f"{author} · {format_review_round(row.get('review_revision', 0), lang)}")
        render_history_settings(row.get('parameters', {}), lang)
        try:
            original, result = repo.images(user, case_id, selected)
        except Exception:
            st.warning('저장된 영상이 없거나 현재 서버에서 열 수 없습니다.' if ko else 'Saved images unavailable on this server.')
            return
        number = row.get('slice_number', '—')
        image_ref = f"{number}번 단면" if ko else f"Slice {number}"
        if row.get('algorithm') == 'canny':
            image_ref += " · ROI"
        with st.container(key=f"d_processing_history_images_{case_id}"):
            left, right = st.columns(2)
            left.image(original, caption=f"{'원본' if ko else 'Original'} · {image_ref}", width=512)
            right.image(result, caption=f"{'처리 결과' if ko else 'Processed'} · {image_ref}", width=512)
