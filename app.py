from base64 import b64encode
from copy import deepcopy
from hashlib import sha256
from html import escape
from io import BytesIO
from pathlib import Path

import altair as alt
import numpy as np
import pandas as pd
import streamlit as st
from PIL import Image, ImageDraw

from connected_components import measure_connected_components, overlay_components
from ct_analysis import TumorMeasurement, build_analysis_slices, measure_tumor
from ct_case import has_case_ct_reference, load_case_ct, load_case_seg
from processing_clahe import apply_clahe_rgb
import cv2
from processing_bilateral import process_dicom_bilateral, DIAMETER, SIGMA_SPACE
from bilateral_ui import render_bilateral_roi
from dicom_ct import (
    CT_PREVIEW_COLUMNS,
    DicomReadError,
    render_ct_contour_png,
    render_ct_png,
    render_ct_preview_sheet,
)
from i18n import (
    LANG_CHOICES,
    LANG_KO,
    label_case_name,
    label_exam,
    label_method,
    label_roi_mode,
    label_source,
    label_status,
    lang_to_choice,
    method_caption,
    normalize_lang,
    t,
)
from roi_analysis import build_measurement_summary, normalize_roi_bounds, summarize_roi

import ai_segmentation_ui
import auth_ui
import review_ui
import report_ui
import processing_canny_ui
import processing_ui
import workflow_ui
from permissions import REGISTER, REVIEW, can

APP_DIR = Path(__file__).resolve().parent
MOCK_CT_DIR = APP_DIR / "assets" / "mock_ct"
CT_PREVIEW_TILE_SIZE = 256

INK = "#09090B"
INK_3 = "#71717A"
LINE = "#E4E4E7"
LINE_STRONG = "#D4D4D8"
STAGE = "#080809"
STAGE_AXIS = "#A1A1AA"
STAGE_ACTIVE = "#FFFFFF"
STAGE_MUTED = "#3F3F46"
CHART_BAR = "#18181B"
SANS_FONT = "IBM Plex Sans KR"
MONO_FONT = "IBM Plex Mono"

REVIEW_STATUSES = ["검토 대기", "검토 중", "검토 완료"]
STATUS_STYLES = {
    "검토 대기": ("waiting", "○"),
    "검토 중": ("progress", "●"),
    "검토 완료": ("done", "✓"),
}
PROCESSING_METHODS = [
    "CLAHE 대비 보정",
    "양방향 필터",
    "Canny 경계 검출",
    "2D 연결 성분 분석",
]
ROI_MODES = ["영상에서 드래그", "좌표 슬라이더"]

FLOATING_DOCK_HTML = (
    '<nav class="floating-dock" role="navigation" aria-label="빠른 이동 도구 바">'
    '<button type="button" class="dock-btn" data-dock-action="cases" data-tooltip="케이스 목록" aria-label="케이스 목록">'
    '<svg viewBox="0 0 24 24" aria-hidden="true">'
    '<rect x="3.5" y="3.5" width="7" height="7" rx="1.6"></rect>'
    '<rect x="13.5" y="3.5" width="7" height="7" rx="1.6"></rect>'
    '<rect x="3.5" y="13.5" width="7" height="7" rx="1.6"></rect>'
    '<rect x="13.5" y="13.5" width="7" height="7" rx="1.6"></rect>'
    "</svg></button>"
    '<button type="button" class="dock-btn" data-dock-action="second" data-tooltip="검색" aria-label="검색">'
    '<svg class="icon-search" viewBox="0 0 24 24" aria-hidden="true">'
    '<circle cx="11" cy="11" r="6.5"></circle>'
    '<path d="M20 20l-4.2-4.2"></path>'
    "</svg>"
    '<svg class="icon-sliders" viewBox="0 0 24 24" aria-hidden="true" hidden>'
    '<path d="M4 7h16M4 17h16"></path>'
    '<circle cx="9" cy="7" r="2.2" fill="currentColor"></circle>'
    '<circle cx="15" cy="17" r="2.2" fill="currentColor"></circle>'
    "</svg></button>"
    '<button type="button" class="dock-btn" data-dock-action="viewer" data-tooltip="CT 뷰어" aria-label="CT 뷰어">'
    '<svg viewBox="0 0 24 24" aria-hidden="true">'
    '<path d="M12 3.5L3.5 8 12 12.5 20.5 8 12 3.5z"></path>'
    '<path d="M3.5 12.2L12 16.7l8.5-4.5"></path>'
    '<path d="M3.5 16.4L12 20.9l8.5-4.5"></path>'
    "</svg></button>"
    '<button type="button" class="dock-btn" data-dock-action="roi" data-tooltip="ROI 분석" aria-label="ROI 분석">'
    '<svg viewBox="0 0 24 24" aria-hidden="true">'
    '<path d="M4 9V6a2 2 0 0 1 2-2h3"></path>'
    '<path d="M15 4h3a2 2 0 0 1 2 2v3"></path>'
    '<path d="M20 15v3a2 2 0 0 1-2 2h-3"></path>'
    '<path d="M9 20H6a2 2 0 0 1-2-2v-3"></path>'
    '<circle cx="12" cy="12" r="2.6"></circle>'
    "</svg></button>"
    '<button type="button" class="dock-btn" data-dock-action="memo" data-tooltip="검토 메모" aria-label="검토 메모">'
    '<svg viewBox="0 0 24 24" aria-hidden="true">'
    '<path d="M7 3.5h7.5L19.5 8.5V19a1.5 1.5 0 0 1-1.5 1.5H7A1.5 1.5 0 0 1 5.5 19V5A1.5 1.5 0 0 1 7 3.5z"></path>'
    '<path d="M14 3.5v5h5"></path>'
    '<path d="M9 12.5h6M9 16h4"></path>'
    "</svg></button>"
    "</nav>"
)

PERSISTENT_KEY_PREFIXES = (
    "ui_lang",
    "case_query",
    "status_filter",
    "case_view_mode",
    "slice_",
    "contour_",
    "compare_processing_",
    "processing_method_",
    "brightness_",
    "b_canny_",
    "show_roi_",
    "roi_mode_",
)


def current_lang() -> str:
    return normalize_lang(st.session_state.get("ui_lang", LANG_KO))


def _sync_language():
    choice = st.session_state.get("ui_lang_control")
    if choice is None:
        st.session_state["ui_lang_control"] = lang_to_choice(current_lang())
        return
    st.session_state["ui_lang"] = normalize_lang(choice)


st.set_page_config(page_title=t("app_title", current_lang()), layout="wide")
st.html("<style>" + (APP_DIR / "assets" / "app.css").read_text(encoding="utf-8") + "</style>")
current_user = auth_ui.require_login()

ct_viewport_component = st.components.v2.component(
    "ct_viewport",
    html=(
        '<div class="ct-view-controls" role="group" aria-label="CT 보기 조작">'
        '<button type="button" data-view-action="zoom-out" aria-label="축소">− 축소</button>'
        '<output aria-label="현재 배율">100%</output>'
        '<button type="button" data-view-action="zoom-in" aria-label="확대">+ 확대</button>'
        '<button type="button" data-view-action="reset">초기화</button>'
        "</div>"
        '<div class="ct-slice-preview" role="region" aria-label="CT 영상" tabindex="0">'
        '<div class="ct-view-content">'
        '<img alt="CT 단면" draggable="false"><canvas hidden aria-hidden="true"></canvas>'
        "</div>"
        "</div>"
    ),
    js=(APP_DIR / "assets" / "ct_slice_preview.js").read_text(encoding="utf-8"),
    isolate_styles=False,
)
floating_dock_component = st.components.v2.component(
    "floating_dock",
    html=FLOATING_DOCK_HTML,
    js=(APP_DIR / "assets" / "floating_dock.js").read_text(encoding="utf-8"),
    isolate_styles=False,
)

for state_key in list(st.session_state.keys()):
    if str(state_key).startswith(PERSISTENT_KEY_PREFIXES):
        st.session_state[state_key] = st.session_state[state_key]


def draw_roi_overlay(source: Image.Image, bounds: tuple[int, int, int, int]) -> Image.Image:
    """Draw a sleek Swiss monochrome ROI overlay with subtle tint & crisp white corner brackets."""
    x0, x1, y0, y1 = bounds
    base = source.convert("RGBA")
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    rx0, rx1 = x0, max(x0, x1 - 1)
    ry0, ry1 = y0, max(y0, y1 - 1)

    # Subtle pure-white translucent interior fill + hairline frame
    draw.rectangle((rx0, ry0, rx1, ry1), fill=(255, 255, 255, 28), outline=(255, 255, 255, 190), width=1)

    # Architectural pure-white corner brackets
    box_w = max(1, rx1 - rx0)
    box_h = max(1, ry1 - ry0)
    arm = max(6, min(18, box_w // 4, box_h // 4))
    stroke = 3
    white = (255, 255, 255, 255)
    # Top-left
    draw.line([(rx0, ry0), (rx0 + arm, ry0)], fill=white, width=stroke)
    draw.line([(rx0, ry0), (rx0, ry0 + arm)], fill=white, width=stroke)
    # Top-right
    draw.line([(rx1 - arm, ry0), (rx1, ry0)], fill=white, width=stroke)
    draw.line([(rx1, ry0), (rx1, ry0 + arm)], fill=white, width=stroke)
    # Bottom-left
    draw.line([(rx0, ry1), (rx0 + arm, ry1)], fill=white, width=stroke)
    draw.line([(rx0, ry1 - arm), (rx0, ry1)], fill=white, width=stroke)
    # Bottom-right
    draw.line([(rx1 - arm, ry1), (rx1, ry1)], fill=white, width=stroke)
    draw.line([(rx1, ry1 - arm), (rx1, ry1)], fill=white, width=stroke)

    return Image.alpha_composite(base, overlay).convert("RGB")


def select_roi_by_drag(source, key, *, saved_bounds=None):
    width, height = source.size
    canvas_source = draw_roi_overlay(source, saved_bounds) if saved_bounds is not None else source
    preview = canvas_source.copy()
    preview.thumbnail((280, 280))
    buffer = BytesIO()
    preview.save(buffer, format="PNG")
    image_url = "data:image/png;base64," + b64encode(buffer.getvalue()).decode("ascii")

    brush = alt.selection_interval(
        name="roi_box",
        encodings=["x", "y"],
        translate=False,
        zoom=False,
        mark=alt.BrushConfig(
            fill=STAGE_ACTIVE,
            fillOpacity=0.14,
            stroke=STAGE_ACTIVE,
            strokeWidth=2,
        ),
    )
    chart = (
        alt.Chart(alt.Data(values=[{"x": width / 2, "y": height / 2, "url": image_url}]))
        .mark_image(
            width=alt.ExprRef(expr="width"),
            height=alt.ExprRef(expr="height"),
            aspect=False,
            tooltip=None,
        )
        .encode(
            x=alt.X("x:Q", axis=None, scale=alt.Scale(domain=[0, width], nice=False)),
            y=alt.Y("y:Q", axis=None, scale=alt.Scale(domain=[height, 0], nice=False)),
            url="url:N",
        )
        .properties(
            width=preview.width,
            height=preview.height,
            padding=0,
            autosize="none",
        )
        .add_params(brush)
        .configure(background=STAGE)
        .configure_view(stroke=None)
    )

    event = st.altair_chart(
        chart,
        key=f"roi_drag_{key}",
        theme=None,
        use_container_width=False,
        on_select="rerun",
    )
    box = event.selection.get("roi_box", {})
    if not box.get("x") or not box.get("y"):
        return None

    return box["x"][0], box["x"][1], box["y"][0], box["y"][1]


def reset_slice_roi(roi_key):
    if auth_ui.require_permission(REVIEW) is None:
        return
    st.session_state.pop(ai_segmentation_ui.RESULT_KEY, None)
    st.session_state.setdefault("roi_by_slice", {}).pop(roi_key, None)
    st.session_state.pop(f"roi_x_{roi_key}", None)
    st.session_state.pop(f"roi_y_{roi_key}", None)
    rev_key = f"roi_drag_rev_{roi_key}"
    st.session_state[rev_key] = st.session_state.get(rev_key, 0) + 1


initial_cases = {}

# A 담당(case_ui.py): Firestore에 등록된 케이스와 위 모의 케이스를 합쳐 읽습니다.
import case_ui  # noqa: E402
import case_delete_ui  # noqa: E402

cases = workflow_ui.visible_cases(current_user, case_ui.load_cases(initial_cases))
if st.session_state.pop("d_workflow_error", None):
    st.error("검토 상태 변경을 확인하지 못했습니다. 현재 상태를 확인해 주세요. / Status change not confirmed.")

mock_ct_images = {}

mock_measurements = {}

review_statuses = {}  # Firestore 상태를 사용하고 세션 상태는 덮어쓰지 않습니다.
uploads_by_case = st.session_state.setdefault("uploaded_ct_images", {})
roi_by_slice = st.session_state.setdefault("roi_by_slice", {})


def open_viewer(case_id):
    st.session_state["viewer_case_id"] = case_id


def close_viewer(case_id):
    st.session_state["selected_case_id"] = case_id
    st.session_state.pop("viewer_case_id", None)


def move_to_slice(slice_key, number, total_slices):
    st.session_state[slice_key] = min(max(number, 1), total_slices)


def keep_choice(key, fallback):
    if st.session_state.get(key) is None:
        st.session_state[key] = fallback


@st.cache_data(show_spinner=False)
def image_data_url(image_bytes, max_side=480):
    with Image.open(BytesIO(image_bytes)) as image:
        preview = image.convert("RGB")
    preview.thumbnail((max_side, max_side))
    buffer = BytesIO()
    preview.save(buffer, format="PNG")
    return "data:image/png;base64," + b64encode(buffer.getvalue()).decode("ascii")


def status_badge(status, lang=LANG_KO):
    style_key = STATUS_STYLES[status][0]
    return f'<span class="badge badge-{style_key}">{escape(label_status(status, lang))}</span>'


def render_app_bar(case_name=None, *, has_selected=True):
    lang = current_lang()
    st.session_state.setdefault("ui_lang", lang)
    st.session_state.setdefault("ui_lang_control", lang_to_choice(lang))

    if case_name is None:
        crumbs = f'<span class="is-current">{escape(t("case_list_title", lang))}</span>'
        viewer_cls = "" if has_selected else " is-disabled"
        center_nav = (
            f'<nav class="appbar-nav" aria-label="{escape(t("section_nav_aria", lang))}">'
            f'<a href="#top" class="is-active" data-nav-action="cases-top">{escape(t("nav_cases_tab", lang))}</a>'
            f'<a href="#viewer" class="{viewer_cls.strip()}" data-nav-action="open-viewer">{escape(t("nav_viewer_tab", lang))}</a>'
            "</nav>"
        )
    else:
        crumbs = (
            f'<span>{escape(t("case_list_title", lang))}</span>'
            '<span aria-hidden="true">/</span>'
            f'<span class="is-current mono">{escape(case_name)}</span>'
        )
        center_nav = (
            f'<nav class="appbar-nav" aria-label="{escape(t("section_nav_aria", lang))}">'
            f'<a href="#section-viewer" class="is-active" data-section="section-viewer">{escape(t("nav_01_viewer", lang))}</a>'
            f'<a href="#section-processing" data-section="section-processing">{escape(t("nav_02_compare", lang))}</a>'
            f'<a href="#section-roi" data-section="section-roi">{escape(t("nav_03_roi", lang))}</a>'
            f'<a href="#section-summary" data-section="section-summary">{escape(t("nav_04_summary", lang))}</a>'
            f'<a href="#section-memo" data-section="section-memo">{escape(t("nav_05_memo", lang))}</a>'
            "</nav>"
        )

    st.html(
        '<header class="appbar"><div class="appbar-inner">'
        '<div class="appbar-brand">'
        '<span class="appbar-logo" aria-hidden="true"></span>'
        f'<span class="appbar-name">{escape(t("app_title", lang))}</span>'
        '<span class="appbar-divider"></span>'
        f'<nav class="appbar-crumbs" aria-label="{escape(t("nav_aria", lang))}">{crumbs}</nav>'
        "</div>"
        f"{center_nav}"
        '<div class="appbar-right">'
        f'<span class="appbar-badge">{escape(t("app_badge", lang))}</span>'
        "</div>"
        "</div></header>"
    )
    with st.container(key="lang_switcher"):
        st.segmented_control(
            t("lang_aria", lang),
            list(LANG_CHOICES),
            key="ui_lang_control",
            on_change=_sync_language,
            label_visibility="collapsed",
        )

    auth_ui.render_account(current_user, lang)


def render_floating_dock(mode: str, *, has_selected: bool = False):
    lang = current_lang()
    floating_dock_component(
        key=f"floating_dock_{mode}_{lang}",
        data={
            "mode": mode,
            "hasSelected": has_selected,
            "labels": {
                "dockAria": t("dock_aria", lang),
                "cases": t("dock_cases", lang),
                "search": t("dock_search", lang),
                "compare": t("dock_compare", lang),
                "viewer": t("dock_viewer", lang),
                "openViewer": t("dock_open_viewer", lang),
                "roi": t("dock_roi", lang),
                "memo": t("dock_memo", lang),
                "viewerOnly": t("dock_viewer_only", lang),
            },
        },
    )


def section_heading(number, title, description, anchor):
    desc_html = f'<span class="section-desc">{escape(description)}</span>' if description else ""
    return (
        f'<div class="section-head" id="{anchor}">'
        f'<span class="section-num">{number}</span>'
        f'<h2 class="section-title">{escape(title)}</h2>'
        f"{desc_html}"
        "</div>"
    )


def reset_brightness(brightness_key):
    st.session_state[brightness_key] = 1.0


def render_measurement_values(summary, lang=LANG_KO):
    name = label_case_name(cases[summary["case_id"]], lang)
    meta_line = t(
        "summary_caption_line",
        lang,
        name=name,
        slice_number=summary["slice_number"],
        source=label_source(summary["source"], lang),
    )
    area = summary["tumor_area_cm2"]
    volume = summary["tumor_volume_ml"]
    area_html = (
        f'{area:.1f}<span class="summary-kpi-unit">cm²</span>'
        if area is not None
        else f'<span class="is-muted">{escape(t("no_measurement", lang))}</span>'
    )
    volume_html = (
        f'{volume:.1f}<span class="summary-kpi-unit">mL</span>'
        if volume is not None
        else f'<span class="is-muted">{escape(t("no_measurement", lang))}</span>'
    )

    roi = summary["roi"]
    if roi is None:
        roi_val_html = f'<span class="is-muted">{escape(t("summary_no_roi", lang))}</span>'
        roi_sub_html = ""
    else:
        bounds = roi["bounds"]
        w = bounds["x1"] - bounds["x0"]
        h = bounds["y1"] - bounds["y0"]
        roi_val_html = (
            f'{roi["mean_brightness"]:.1f}<span class="summary-kpi-unit">/255</span>'
            f' <span class="summary-kpi-sep">·</span> {w}×{h}<span class="summary-kpi-unit">px</span>'
        )
        sub_text = t(
            "roi_bounds_caption",
            lang,
            x0=bounds["x0"],
            x1=bounds["x1"] - 1,
            y0=bounds["y0"],
            y1=bounds["y1"] - 1,
        )
        if roi["area_mm2"] is not None:
            sub_text += f' · {roi["area_mm2"]:,.1f} mm²'
        roi_sub_html = f'<span class="summary-kpi-sub">{escape(sub_text)}</span>'

    st.html(
        '<div class="summary-strip">'
        f'<div class="summary-meta">{escape(meta_line)}</div>'
        '<div class="summary-kpi-grid">'
        '<div class="summary-kpi-cell">'
        f'<span class="summary-kpi-label">{escape(t("summary_metric_area", lang))}</span>'
        f'<span class="summary-kpi-val">{area_html}</span>'
        "</div>"
        '<div class="summary-kpi-cell">'
        f'<span class="summary-kpi-label">{escape(t("summary_metric_volume", lang))}</span>'
        f'<span class="summary-kpi-val">{volume_html}</span>'
        "</div>"
        '<div class="summary-kpi-cell">'
        f'<span class="summary-kpi-label">{escape(t("summary_metric_roi", lang))}</span>'
        f'<span class="summary-kpi-val">{roi_val_html}</span>'
        f"{roi_sub_html}"
        "</div>"
        "</div>"
        "</div>"
    )


def case_slice_numbers(case_id):
    mock_slices = set(mock_ct_images.get(case_id, {}))
    uploaded = set(uploads_by_case.get(case_id, {}))
    return sorted(mock_slices | uploaded)


def load_slice_bytes(case_id, number):
    uploaded = uploads_by_case.get(case_id, {}).get(number)
    if uploaded is not None:
        return uploaded
    file_name = mock_ct_images.get(case_id, {}).get(number)
    if file_name and (MOCK_CT_DIR / file_name).is_file():
        return (MOCK_CT_DIR / file_name).read_bytes()
    return None


@st.cache_data(show_spinner=False, max_entries=2)
def ct_preview_sheet(files: tuple[tuple[Path, int], ...], seg_source=None, _masks=None) -> bytes:
    # seg_source keeps the normal and annotated preview sheets in separate cache entries.
    paths = tuple(path for path, _ in files)
    return render_ct_preview_sheet(paths, CT_PREVIEW_TILE_SIZE, masks=_masks)


def render_ct_viewport(
    image_source,
    viewer_id,
    slice_number,
    slice_count,
    dicom_slices,
    *,
    lang=LANG_KO,
    seg_source=None,
    masks=None,
):
    # Streamlit serves these images at stable media URLs across reruns.
    with st.container(key=f"ct_full_slice_{slice_number}"):
        st.image(image_source, width="stretch", output_format="PNG")
    if len(dicom_slices) > 1:
        try:
            files = tuple((item.path, item.path.stat().st_mtime_ns) for item in dicom_slices)
            sheet = ct_preview_sheet(files, seg_source, _masks=masks)
        except (DicomReadError, OSError):
            sheet = None
        if sheet is not None:
            with st.container(key="ct_preview_sheet"):
                st.image(sheet, width=CT_PREVIEW_TILE_SIZE * CT_PREVIEW_COLUMNS, output_format="JPEG")

    ct_viewport_component(
        key=f"ct_viewport_{viewer_id}_{lang}",
        data={
            "caseId": viewer_id,
            "tileSize": CT_PREVIEW_TILE_SIZE,
            "sliceCount": slice_count,
            "slicePrefix": t("slice_prefix", lang),
            "labels": {
                "zoomOut": t("zoom_out", lang),
                "zoomIn": t("zoom_in", lang),
                "reset": t("zoom_reset", lang),
                "zoomOutAria": t("zoom_out_aria", lang),
                "zoomInAria": t("zoom_in_aria", lang),
                "controlsAria": t("zoom_controls_aria", lang),
                "readoutAria": t("zoom_readout_aria", lang),
                "imageAria": t("ct_image_aria", lang),
                "imageAlt": t("ct_image_alt", lang),
            },
        },
    )


def chart_axis_style(chart):
    return (
        chart.configure(background="#FFFFFF")
        .configure_axis(
            labelFont=MONO_FONT,
            labelFontSize=10.5,
            labelColor=INK_3,
            titleFont=SANS_FONT,
            titleFontSize=11,
            titleFontWeight=500,
            titleColor=INK_3,
            gridColor=LINE,
            domainColor=LINE_STRONG,
            tickColor=LINE_STRONG,
        )
        .configure_view(stroke=None)
    )


@st.cache_data(show_spinner=False, max_entries=32)
def _cached_dicom_summary(case_id, image_ref, seg_ref, series_uid):
    case_stub = {"case_id": case_id}
    if image_ref is not None:
        case_stub["image_ref"] = image_ref
    if seg_ref:
        case_stub["seg_ref"] = seg_ref
    if series_uid:
        case_stub["series_uid"] = series_uid
    ct_slices, ct_error = load_case_ct(case_id, case_stub)
    preview_bytes = None
    preview_number = None
    volume_ml = None
    max_area_cm2 = None
    if ct_slices:
        preview_number = (len(ct_slices) + 1) // 2
        try:
            preview_bytes = render_ct_png(ct_slices[preview_number - 1].path)
        except DicomReadError as exc:
            ct_error = str(exc)
        _, tumor_masks, _ = load_case_seg(case_id, case_stub, ct_slices)
        measurement = measure_tumor(build_analysis_slices(ct_slices, tumor_masks))
        if measurement is not None:
            volume_ml = measurement.volume_ml
            if measurement.areas_mm2:
                max_area_cm2 = max(measurement.areas_mm2.values()) / 100.0
    return {
        "slice_count": len(ct_slices),
        "has_slices": bool(ct_slices),
        "preview_number": preview_number,
        "preview_bytes": preview_bytes,
        "volume_ml": volume_ml,
        "max_area_cm2": max_area_cm2,
        "ct_error": ct_error,
    }


def build_case_preview_info(case_id, case, lang):
    registered_ct = has_case_ct_reference(case)
    is_synthetic = bool(case.get("synthetic"))
    cached = _cached_dicom_summary(
        case_id,
        case.get("image_ref"),
        case.get("seg_ref"),
        case.get("series_uid"),
    )
    if cached["has_slices"] or registered_ct:
        slice_count = cached["slice_count"] if cached["has_slices"] else case.get("slice_count")
        preview_bytes = cached["preview_bytes"]
        preview_number = cached["preview_number"]
        volume_ml = cached["volume_ml"]
        max_area_cm2 = cached["max_area_cm2"]
        ct_error = cached["ct_error"]
        tag = t("card_tag_ai", lang) if is_synthetic else t("card_tag_dicom", lang)
        source_short = t("card_subtitle_synthetic", lang) if is_synthetic else t("card_subtitle_dicom", lang)
        image_label = t("dicom_image_label", lang)
        image_text = (
            t("slice_count_text", lang, count=cached["slice_count"])
            if cached["has_slices"]
            else t("cannot_open", lang)
        )
        volume_label = t("tumor_volume_label", lang)
    else:
        slices = case_slice_numbers(case_id)
        slice_count = case.get("slice_count")
        preview_number = 41 if 41 in slices else (slices[0] if slices else None)
        preview_bytes = load_slice_bytes(case_id, preview_number) if preview_number else None
        measurement = mock_measurements.get(case_id)
        volume_ml = measurement.volume_ml if measurement is not None else None
        max_area_cm2 = (
            max(measurement.areas_mm2.values()) / 100.0
            if measurement is not None and measurement.areas_mm2
            else None
        )
        ct_error = None
        tag = t("card_tag_mock", lang) if preview_bytes is not None else t("card_tag_dicom", lang)
        source_short = t("card_subtitle_mock", lang) if slices else t("card_subtitle_dicom", lang)
        image_label = t("mock_image_label", lang)
        image_text = (
            t("mock_slices_text", lang, slices=" · ".join(map(str, slices)))
            if slices
            else t("none", lang)
        )
        volume_label = t("mock_volume_label", lang)

    exam_short = label_exam(str(case.get("exam") or "CT 검사"), lang).split(" · ")[0]
    slice_part = t("slice_count_text", lang, count=slice_count) if slice_count else "—"
    return {
        "registered_ct": registered_ct,
        "slice_count": slice_count,
        "preview_number": preview_number,
        "preview_bytes": preview_bytes,
        "preview_url": image_data_url(preview_bytes, max_side=360) if preview_bytes is not None else None,
        "tag": tag,
        "subtitle": f"{exam_short} · {source_short} · {slice_part}",
        "image_label": image_label,
        "image_text": image_text,
        "volume_label": volume_label,
        "volume_ml": volume_ml,
        "volume_text": f"{volume_ml:.1f} mL" if volume_ml is not None else "—",
        "max_area_cm2": max_area_cm2,
        "ct_error": ct_error,
    }


def render_case_list():
    lang = current_lang()
    render_app_bar(has_selected=bool(cases))
    case_ui.render_storage_notice(lang=lang)
    case_delete_ui.render_result(lang)
    if not cases and can(current_user, REVIEW):
        st.info("배정된 케이스가 없습니다. 등록자에게 배정을 요청해 주세요." if lang == LANG_KO else "No assigned cases. Ask a registrar to assign a case.")

    def _status_of(case):
        return case_ui.displayed_status(case, review_statuses, REVIEW_STATUSES)

    counts = case_ui.count_by_status(cases, REVIEW_STATUSES, _status_of)
    stats_bits = [f"<strong>{escape(t('cases_total_inline', lang, count=len(cases)))}</strong>"]
    for status_name in REVIEW_STATUSES:
        stats_bits.append(
            f"<span><strong>{counts[status_name]}</strong> {escape(label_status(status_name, lang))}</span>"
        )
    inline_stats = '<span class="cases-inline-stats">' + " · ".join(stats_bits) + "</span>"

    title_col, action_col = st.columns([3, 1], vertical_alignment="bottom")
    title_col.html(
        '<div class="cases-header-row">'
        "<div>"
        f'<h1 class="page-title">{escape(t("case_list_title", lang))}</h1>'
        f'<p class="page-desc">{escape(t("case_list_desc", lang))}</p>'
        "</div>"
        f"{inline_stats}"
        "</div>"
    )
    if can(current_user, REGISTER):
        with action_col.container(horizontal=True, horizontal_alignment="right"):
            with st.popover(t("register_case", lang), icon=":material/add:"):
                case_ui.render_register_form(cases, lang=lang)

    card_previews = {
        cid: ({} if case_obj.get("deletion_pending") else build_case_preview_info(cid, case_obj, lang))
        for cid, case_obj in cases.items()
    }

    list_col, detail_col = st.columns([2.35, 1], gap="large")
    selected_case = None

    with list_col:
        selected_case = case_ui.render_case_table(
            cases,
            review_statuses,
            REVIEW_STATUSES,
            {status: mark for status, (_, mark) in STATUS_STYLES.items()},
            lang=lang,
            card_previews=card_previews,
            on_open_viewer=open_viewer,
        )

    with detail_col.container(border=True, key="card_detail", gap="medium"):
        if selected_case is None:
            st.html(
                '<div class="detail-head">'
                f'<span class="overline">{escape(t("selected_case_overline", lang))}</span>'
                f'<div class="thumb-empty">{escape(t("select_case_prompt", lang))}</div></div>'
            )
            render_floating_dock("list", has_selected=False)
            return

        selected_id = selected_case["케이스 ID"]
        case = cases[selected_id]
        if case.get("deletion_pending"):
            st.subheader(selected_id)
            case_delete_ui.render_delete(current_user, case, lang)
            render_floating_dock("list", has_selected=False)
            return
        display_name = escape(label_case_name(case, lang))
        info = card_previews[selected_id]
        slice_count = info["slice_count"]
        preview_bytes = info["preview_bytes"]
        preview_number = info["preview_number"]
        registered_ct = info["registered_ct"]
        ct_error = info["ct_error"]

        if preview_bytes is not None:
            alt_text = escape(t("thumb_alt", lang, name=label_case_name(case, lang), number=preview_number))
            chip_text = escape(t("key_slice_chip", lang, current=preview_number, total=slice_count))
            thumbnail = (
                '<div class="thumb">'
                f'<img src="{image_data_url(preview_bytes)}" alt="{alt_text}">'
                f'<span class="thumb-chip">{chip_text}</span>'
                "</div>"
            )
        else:
            missing = t("no_dicom_preview", lang) if registered_ct else t("no_attached_image", lang)
            thumbnail = f'<div class="thumb-empty">{escape(missing)}</div>'

        count_text = t("slice_count_text", lang, count=slice_count) if slice_count is not None else "—"
        volume_ml = info["volume_ml"]
        volume_text = info["volume_text"]
        volume_class = ' class="is-measure"' if volume_ml is not None else ""
        max_area_row = ""
        if info["max_area_cm2"] is not None:
            max_area_row = (
                f"<div><dt>{escape(t('max_area_label', lang))}</dt>"
                f'<dd class="is-measure">{info["max_area_cm2"]:.1f} cm²</dd></div>'
            )

        st.html(
            '<div class="detail-head">'
            f'<span class="overline">{escape(t("selected_case_overline", lang))}</span>'
            '<div class="detail-title">'
            f'<span class="case-id">{display_name}</span>'
            f"{status_badge(selected_case['검토 상태'], lang)}"
            "</div></div>"
            f"{thumbnail}"
            '<dl class="facts">'
            f"<div><dt>{escape(t('col_exam_type', lang))}</dt>"
            f"<dd>{escape(label_exam(str(selected_case['검사 종류']), lang))}</dd></div>"
            f"<div><dt>{escape(t('col_slice_count', lang))}</dt><dd>{escape(count_text)}</dd></div>"
            f"<div><dt>{escape(info['image_label'])}</dt><dd>{escape(info['image_text'])}</dd></div>"
            f"{max_area_row}"
            f"<div><dt>{escape(info['volume_label'])}</dt><dd{volume_class}>{escape(volume_text)}</dd></div>"
            "</dl>"
        )
        workflow_ui.render_assignment(current_user, case, lang)
        case_delete_ui.render_delete(current_user, case, lang)
        if ct_error and registered_ct:
            st.warning(ct_error)
        st.button(
            t("open_viewer", lang),
            key="open_selected_viewer",
            type="primary",
            icon=":material/arrow_forward:",
            width="stretch",
            on_click=open_viewer,
            args=(selected_id,),
        )
    render_floating_dock("list", has_selected=True)


def render_viewer(viewer_id):
    lang = current_lang()
    case = cases[viewer_id]
    registered_ct = has_case_ct_reference(case)
    dicom_slices, dicom_error = load_case_ct(viewer_id, case)
    is_dicom = bool(dicom_slices)
    use_mock = not (registered_ct or is_dicom)
    seg_source, tumor_masks, seg_error = (
        load_case_seg(viewer_id, case, dicom_slices) if is_dicom else (None, {}, None)
    )
    total_slices = len(dicom_slices) if is_dicom else (case.get("slice_count") or 1)
    slice_key = f"slice_{viewer_id}"
    contour_key = f"contour_{viewer_id}"
    case_images = mock_ct_images.get(viewer_id, {}) if use_mock else {}
    analysis_slices = build_analysis_slices(dicom_slices, tumor_masks)
    measurement = mock_measurements.get(viewer_id) if use_mock else measure_tumor(analysis_slices)
    areas_cm2 = (
        {number: area / 100 for number, area in measurement.areas_mm2.items()}
        if measurement is not None
        else {}
    )
    area_title = t("area_title_dicom", lang) if is_dicom else t("area_title_mock", lang)
    uploaded_slices = uploads_by_case.setdefault(viewer_id, {}) if use_mock else {}
    viewer_status = case_ui.displayed_status(case, {}, REVIEW_STATUSES)
    saved_report = report_ui.load_report(current_user, viewer_id)

    if total_slices == 1:
        slice_number = 1
    else:
        move_to_slice(slice_key, st.session_state.get(slice_key, 1), total_slices)
        slice_number = st.session_state[slice_key]

    display_name = label_case_name(case, lang)
    render_app_bar(display_name)
    st.html('<div id="section-viewer" class="viewer-anchor" aria-hidden="true"></div>')

    with st.container(horizontal=True, vertical_alignment="center", gap="medium"):
        st.button(
            t("back_to_list", lang),
            key="back_to_list",
            icon=":material/arrow_back:",
            type="tertiary",
            on_click=close_viewer,
            args=(viewer_id,),
        )
        meta = label_exam(str(case.get("exam") or "CT 검사"), lang)
        if not (registered_ct and dicom_error):
            meta += " · " + t("meta_slices", lang, count=total_slices)
        if measurement is not None and use_mock:
            meta += " · " + t("meta_mock_measurements", lang)
        st.html(
            '<div class="viewer-title">'
            '<div class="viewer-title-row">'
            f'<h1 class="viewer-id">{escape(display_name)}</h1>{status_badge(viewer_status, lang)}'
            "</div>"
            f'<span class="caption">{escape(meta)}</span>'
            "</div>",
            width="stretch",
        )

        if use_mock and can(current_user, REGISTER):
            with st.popover(t("attach_png", lang), icon=":material/attach_file:"):
                with st.form(f"attach_ct_{viewer_id}_{slice_number}", clear_on_submit=True):
                    png_file = st.file_uploader(t("mock_ct_png", lang), type=["png"])
                    attach_clicked = st.form_submit_button(t("attach_submit", lang), type="primary")

                if attach_clicked and auth_ui.require_permission(REGISTER) is not None:
                    if png_file is None:
                        st.warning(t("attach_warning", lang))
                    else:
                        image_bytes = png_file.getvalue()
                        try:
                            with Image.open(BytesIO(image_bytes), formats=("PNG",)) as image:
                                image.load()
                        except (OSError, SyntaxError, Image.DecompressionBombError):
                            st.error(t("attach_invalid", lang))
                        else:
                            uploaded_slices[slice_number] = image_bytes
                            st.success(
                                t("attach_success", lang, case_id=viewer_id, slice_number=slice_number)
                            )

        if can(current_user, REVIEW) and viewer_status == "검토 대기":
            st.button(
                t("start_review", lang),
                key=f"start_review_{viewer_id}",
                type="primary",
                icon=":material/play_arrow:",
                on_click=workflow_ui.set_review_status,
                args=(viewer_id, "검토 중"),
            )
        elif can(current_user, REVIEW) and viewer_status == "검토 중":
            st.button(
                t("complete_review", lang),
                key=f"complete_review_{viewer_id}",
                type="primary",
                icon=":material/check:",
                on_click=workflow_ui.set_review_status,
                args=(viewer_id, "검토 완료"),
                disabled=not report_ui.is_ready(saved_report, current_user, viewer_id, case.get('review_revision', 0)),
                help="요약 리포트를 먼저 저장하세요." if lang == LANG_KO else "Save the summary report first.",
            )
        elif can(current_user, REVIEW) and viewer_status == "검토 완료":
            with st.popover("검토 완료 취소" if lang == LANG_KO else "Reopen review"):
                st.caption("기존 기록은 유지되며 다시 검토 중으로 변경됩니다." if lang == LANG_KO else "Existing records are retained and review resumes.")
                st.button(
                    "취소하고 재검토" if lang == LANG_KO else "Confirm reopen",
                    key=f"reopen_review_{viewer_id}",
                    on_click=workflow_ui.reopen_review, args=(viewer_id,),
                )

    if dicom_error:
        if registered_ct:
            st.error(t("dicom_open_error", lang, error=dicom_error))
            return
        st.warning(t("dicom_fallback_warning", lang, error=dicom_error))

    uploaded_image = uploaded_slices.get(slice_number)
    original_bytes = uploaded_image
    file_name = case_images.get(slice_number)
    overlay_path = None
    image_error = None
    tumor_mask = None

    if is_dicom:
        analysis_slice = analysis_slices[slice_number - 1]
        tumor_mask = analysis_slice.tumor_mask
        try:
            original_bytes = analysis_slice.display_png()
        except DicomReadError as exc:
            image_error = str(exc)
    elif uploaded_image is None and file_name:
        candidate = MOCK_CT_DIR / file_name
        if candidate.is_file():
            original_bytes = candidate.read_bytes()
            overlay_candidate = candidate.with_name(f"{candidate.stem}_overlay.png")
            if overlay_candidate.is_file():
                overlay_path = overlay_candidate
        else:
            image_error = f"{file_name}"

    ct_slice = analysis_slice.ct_slice if is_dicom else None
    source_kind = "dicom" if is_dicom else "mock"
    if is_dicom and case.get("synthetic"):
        source_kind = "synthetic_dicom"
    image_hash = None
    roi_key = None
    if ct_slice is not None:
        roi_key = f"{viewer_id}_{ct_slice.series_instance_uid}_{ct_slice.sop_instance_uid}"
    elif original_bytes is not None:
        if uploaded_image is not None:
            source_kind = "uploaded_png"
        image_hash = sha256(original_bytes).hexdigest()
        roi_key = f"{viewer_id}_mock_{slice_number}_{image_hash}"

    summary = build_measurement_summary(
        case_id=viewer_id,
        slice_number=slice_number,
        source=source_kind,
        ct_slice=ct_slice,
        image_sha256=image_hash,
        measurement=measurement,
    )

    overlay_slices = [
        number
        for number, name in sorted(case_images.items())
        if (MOCK_CT_DIR / f"{Path(name).stem}_overlay.png").is_file()
    ]
    contour_requested = st.session_state.get(contour_key, False)
    show_mock_contour = overlay_path is not None and contour_requested
    show_dicom_contour = bool(tumor_masks) and contour_requested
    image_source = str(overlay_path) if show_mock_contour else original_bytes
    if show_dicom_contour and tumor_mask is not None and original_bytes is not None:
        try:
            image_source = render_ct_contour_png(original_bytes, tumor_mask)
        except DicomReadError as exc:
            seg_error = str(exc)
            show_dicom_contour = False

    stage_col, side_col = st.columns([2.75, 1], gap="medium")

    with stage_col.container(key="stage"):
        source_label = label_source(source_kind, lang)
        contour_chip = ""
        if show_dicom_contour:
            contour_chip = f'<span class="chip is-contour">{escape(t("contour_on_dicom", lang))}</span>'
        elif show_mock_contour:
            contour_chip = f'<span class="chip is-contour">{escape(t("contour_on_mock", lang))}</span>'
        slice_prefix = escape(t("slice_prefix", lang))
        st.html(
            '<div class="stage-bar"><div class="stage-chips">'
            f'<span class="chip is-strong" data-slice-prefix="{slice_prefix}">{slice_prefix} {slice_number} / {total_slices}</span>'
            f'<span class="chip">{escape(source_label)}</span>'
            f"</div>{contour_chip}</div>"
        )

        with st.container(key="stage_image"):
            if image_source is not None:
                render_ct_viewport(
                    image_source,
                    viewer_id,
                    slice_number,
                    total_slices,
                    dicom_slices,
                    lang=lang,
                    seg_source=seg_source if show_dicom_contour else None,
                    masks=tumor_masks if show_dicom_contour else None,
                )
            else:
                if image_error:
                    hint = escape(image_error)
                elif case_images:
                    available = " · ".join(str(number) for number in sorted(case_images))
                    hint = escape(t("stage_empty_available", lang, available=available))
                else:
                    hint = escape(t("stage_empty_upload", lang))
                st.html(
                    '<div class="stage-empty">'
                    f'<strong>{escape(t("stage_empty_title", lang, slice_number=slice_number))}</strong>'
                    f"<span>{hint}</span>"
                    "</div>"
                )

        if total_slices > 1:
            with st.container(horizontal=True, vertical_alignment="center", gap="small", key="slice_row"):
                st.button(
                    "",
                    key=f"prev_slice_{viewer_id}",
                    icon=":material/chevron_left:",
                    help=t("prev_slice", lang),
                    on_click=move_to_slice,
                    args=(slice_key, slice_number - 1, total_slices),
                    disabled=slice_number <= 1,
                )
                st.slider(
                    t("slice_slider_label", lang),
                    min_value=1,
                    max_value=total_slices,
                    key=slice_key,
                    label_visibility="collapsed",
                    width="stretch",
                )
                st.button(
                    "",
                    key=f"next_slice_{viewer_id}",
                    icon=":material/chevron_right:",
                    help=t("next_slice", lang),
                    on_click=move_to_slice,
                    args=(slice_key, slice_number + 1, total_slices),
                    disabled=slice_number >= total_slices,
                )

        if areas_cm2:
            measurements = []
            for number, area in areas_cm2.items():
                measurements.append({
                    "slice_number": number,
                    "area_cm2": area,
                    "is_current": number == slice_number,
                    "label": f"{number} · {area:.1f} cm²",
                })
            chart_key = f"area_chart_{viewer_id}_{slice_number}_{lang}"

            def move_to_selected_slice():
                chart_selection = st.session_state[chart_key]["selection"]
                points = chart_selection.get("area_point", [])
                if points:
                    move_to_slice(slice_key, int(points[0]["slice_number"]), total_slices)

            point_selection = alt.selection_point(
                name="area_point",
                fields=["slice_number"],
                on="click",
                toggle=False,
            )
            tick_values = sorted({1, total_slices} | set(range(20, total_slices, 20)))
            x = alt.X(
                "slice_number:Q",
                title=None,
                scale=alt.Scale(domain=[1, total_slices], nice=False, zero=False),
                axis=alt.Axis(
                    values=tick_values,
                    format="d",
                    labelColor=STAGE_AXIS,
                    labelFont=MONO_FONT,
                    labelFontSize=10.5,
                    domainColor="#27272A",
                    ticks=False,
                    grid=False,
                    labelPadding=8,
                ),
            )
            max_area_slice = max(areas_cm2, key=areas_cm2.get)
            max_area = areas_cm2[max_area_slice]
            y = alt.Y(
                "area_cm2:Q",
                axis=None,
                scale=alt.Scale(domain=[0, max_area * 1.4]),
            )
            slice_intervals = max(1, total_slices - 1)
            chart = (
                alt.Chart(alt.Data(values=measurements))
                .mark_bar(
                    width=alt.ExprRef(expr=f"min(11, width / {slice_intervals} * 0.78)"),
                    cornerRadiusTopLeft=4,
                    cornerRadiusTopRight=4,
                    cursor="pointer",
                )
                .encode(
                    x=x,
                    y=y,
                    color=alt.condition(
                        "datum.is_current",
                        alt.value(STAGE_ACTIVE),
                        alt.value(STAGE_MUTED),
                    ),
                    tooltip=[
                        alt.Tooltip("slice_number:Q", title=t("tooltip_slice", lang)),
                        alt.Tooltip("area_cm2:Q", title=f"{area_title} (cm²)", format=".1f"),
                    ],
                )
                .add_params(point_selection)
                .properties(height=104, padding={"left": 48, "right": 48, "top": 6, "bottom": 4})
                .configure(background=STAGE)
                .configure_view(stroke=None)
            )

            st.html(
                '<div class="stage-label">'
                f'<strong>{escape(t("area_chart_title", lang, area_title=area_title))}</strong>'
                f'<span>{escape(t("area_chart_hint", lang))}</span>'
                "</div>"
            )
            st.altair_chart(
                chart,
                key=chart_key,
                on_select=move_to_selected_slice,
                theme=None,
                width="stretch",
            )
            st.button(
                t("max_area_button", lang, slice_number=max_area_slice),
                key=f"max_area_slice_{viewer_id}",
                on_click=move_to_slice,
                args=(slice_key, max_area_slice, total_slices),
                disabled=slice_number == max_area_slice,
            )

    with side_col:
        current_area = summary["tumor_area_cm2"]
        if current_area is not None:
            slice_value = (
                f'<span class="metric-value">{current_area:.1f}'
                '<span class="metric-unit">cm²</span></span>'
            )
            slice_caption = area_title
        else:
            slice_value = f'<span class="metric-value is-empty">{escape(t("no_measurement", lang))}</span>'
            if is_dicom:
                if measurement is not None:
                    slice_caption = t("no_seg_this_slice", lang)
                elif seg_error:
                    slice_caption = seg_error
                elif seg_source is None:
                    slice_caption = t("no_seg_connected", lang)
                else:
                    slice_caption = t("empty_seg_mask", lang)
            elif uploaded_image is not None:
                slice_caption = t("uploaded_no_measurement", lang)
            elif areas_cm2:
                measured = " · ".join(str(number) for number in sorted(areas_cm2))
                slice_caption = t("measured_slices_hint", lang, slices=measured)
            else:
                slice_caption = t("no_mock_measurements", lang)

        volume_ml = summary["tumor_volume_ml"]
        if volume_ml is None:
            case_value = '<span class="metric-duo-bottom-value is-empty">—</span>'
        else:
            case_value = (
                f'<span class="metric-duo-bottom-value">{volume_ml:.1f}'
                '<span class="metric-unit">mL</span></span>'
            )
        volume_caption = t("volume_caption_dicom", lang) if is_dicom else t("volume_caption_mock", lang)
        volume_error_html = (
            f'<div class="metric-duo-sub">{escape(measurement.volume_error)}</div>'
            if measurement is not None and measurement.volume_error
            else ""
        )
        st.html(
            '<div class="metric-duo">'
            '<div class="metric-duo-top">'
            f'<span class="overline"><span class="dot"></span>'
            f'{escape(t("this_slice_overline", lang, current=slice_number, total=total_slices))}</span>'
            f'{slice_value}<span class="metric-caption">{escape(slice_caption)}</span>'
            "</div>"
            '<div class="metric-duo-bottom">'
            f'<span class="overline">{escape(t("whole_case_overline", lang))}</span>'
            f"{case_value}"
            "</div>"
            f'<div class="metric-duo-sub">{escape(volume_caption)}</div>'
            f"{volume_error_html}"
            "</div>"
        )

        with st.container(border=True, key="card_display", gap="small"):
            st.html(f'<span class="overline">{escape(t("display_controls_overline", lang))}</span>')
            contour_available = bool(tumor_masks) and not seg_error if is_dicom else overlay_path is not None
            with st.container(key="contour_row"):
                st.toggle(t("contour_toggle", lang), key=contour_key, disabled=not contour_available)
            if seg_error:
                contour_caption = seg_error
            elif is_dicom and tumor_mask is not None:
                contour_caption = t("contour_caption_dicom", lang)
            elif is_dicom and tumor_masks:
                contour_caption = t("contour_caption_dicom_none", lang)
            elif is_dicom and seg_source is None:
                contour_caption = t("no_seg_connected", lang)
            elif is_dicom:
                contour_caption = t("empty_seg_mask", lang)
            elif overlay_path is not None:
                contour_caption = t("contour_caption_mock", lang)
            elif overlay_slices:
                listed = " · ".join(str(number) for number in overlay_slices)
                contour_caption = t("contour_caption_mock_available", lang, slices=listed)
            else:
                contour_caption = t("contour_caption_none", lang)
            st.html(f'<span class="caption">{escape(contour_caption)}</span>')

        quick_card_slot = st.empty()

    canny_panel = None
    bilateral = None
    with st.container(border=True, key="card_processing", gap="medium"):
        with st.container(horizontal=True, vertical_alignment="center"):
            st.html(
                section_heading(
                    "02",
                    t("sec_02_title", lang),
                    t("sec_02_desc", lang),
                    "section-processing",
                ),
                width="stretch",
            )
            compare_enabled = st.toggle(
                t("toggle_compare", lang),
                key=f"compare_processing_{viewer_id}",
                disabled=original_bytes is None,
            )

        if original_bytes is None:
            st.html(f'<div class="notice">{escape(t("need_slice_image", lang))}</div>')
        elif compare_enabled:
            controls_column, images_column = st.columns([1, 2.6], gap="large")

            with controls_column:
                use_brightness = st.checkbox(
                    t("use_brightness", lang),
                    key=f"brightness_enabled_{viewer_id}",
                )
                method = st.radio(
                    t("processing_tool", lang),
                    PROCESSING_METHODS,
                    format_func=lambda item: label_method(item, lang),
                    captions=[method_caption(item, lang) for item in PROCESSING_METHODS],
                    disabled=use_brightness,
                    key=f"processing_method_algorithm_{viewer_id}",
                )
                if use_brightness:
                    method = "밝기 보정"

                with Image.open(BytesIO(original_bytes)) as image:
                    original = np.array(image.convert("RGB"))

                result = None
                regions = []
                empty_message = t("tile_empty", lang)
                factor = 1.0
                param_badge = ""
                processing_parameters = {}

                if method == "밝기 보정":
                    brightness_key = f"brightness_{viewer_id}"
                    st.session_state.setdefault(brightness_key, 1.0)
                    factor = st.slider(
                        t("brightness_factor", lang),
                        min_value=0.5,
                        max_value=2.0,
                        step=0.1,
                        format="×%.1f",
                        key=brightness_key,
                    )
                    scaled = original.astype(np.float32) * factor
                    result = np.clip(scaled, 0, 255).astype(np.uint8)
                    param_badge = f"×{factor:.1f}"
                    processing_parameters = {"factor": factor}
                    st.html(f'<span class="caption">{escape(t("brightness_hint", lang))}</span>')
                    st.button(
                        t("brightness_reset", lang),
                        key=f"reset_brightness_{viewer_id}",
                        type="secondary",
                        on_click=reset_brightness,
                        args=(brightness_key,),
                        disabled=abs(factor - 1.0) < 1e-6,
                    )

                elif method == "CLAHE 대비 보정":
                    clip_val = st.slider(t("clahe_clip", lang), 1.0, 5.0, 2.0, 0.1)
                    tile_val = st.select_slider(t("clahe_tile", lang), options=[4, 8, 16], value=8)
                    result = apply_clahe_rgb(original, clip_val, tile_val)
                    param_badge = f"{clip_val:.1f} · {tile_val}×{tile_val}"
                    processing_parameters = {"clip_limit": clip_val, "tile_size": tile_val}

                elif method == "양방향 필터":
                    sigma_val = st.slider(
                        t("bilateral_sigma", lang), 1, 150, 30,
                        key=f"bilateral_sigma_hu_{viewer_id}",
                    )
                    param_badge = f"σ {sigma_val} HU"
                    if ct_slice is None:
                        empty_message = ("HU 데이터가 있는 DICOM CT 단면이 필요해요."
                                         if lang == LANG_KO else "A DICOM CT slice with HU data is required.")
                        st.caption(empty_message)
                    else:
                        try:
                            bilateral = process_dicom_bilateral(ct_slice.path, sigma_val)
                            if bilateral.display_rgb.shape != original.shape:
                                raise ValueError("CT display shape mismatch.")
                            result = bilateral.display_rgb
                            processing_parameters = {
                                "sigma_hu": sigma_val, "d": DIAMETER,
                                "sigma_space_px": SIGMA_SPACE, "hu_based": True,
                            }
                        except (DicomReadError, ValueError, cv2.error) as exc:
                            bilateral = None
                            empty_message = ("HU 필터 처리 실패: " if lang == LANG_KO else "HU filter failed: ") + str(exc)
                            st.warning(empty_message)

                elif method == "Canny 경계 검출":
                    processing_parameters = processing_canny_ui.render_controls(viewer_id, tumor_mask, lang)

                elif method == "2D 연결 성분 분석":
                    st.caption(t("cc_caption", lang))
                    empty_message = seg_error or t(
                        "no_seg_connected" if seg_source is None else "no_seg_this_slice", lang
                    )
                    if tumor_mask is not None:
                        labels, regions = measure_connected_components(tumor_mask, ct_slice.pixel_spacing_mm)
                        if regions:
                            result = overlay_components(original, labels)
                            param_badge = t("cc_count", lang, count=len(regions))
                            processing_parameters = {"connectivity": 8}

            if method == "Canny 경계 검출":
                # 비교 화면 위치를 확보하고 아래 ROI 영역이 갱신된 뒤 결과를 그립니다.
                canny_panel = images_column, st.container()
            else:
                with images_column:
                    original_column, result_column = st.columns(2, gap="medium")
                    with original_column.container(key="tile_original"):
                        st.image(original, width="stretch")
                        st.html(
                            '<div class="tile-caption">'
                            f'<span>{escape(t("tile_original", lang, slice_number=slice_number))}</span>'
                            '<span class="tile-pill">×1.0</span></div>'
                        )
                    with result_column.container(key="tile_result"):
                        method_label = label_method(method, lang)
                        result_caption = (
                            f'<span>{escape(t("tile_result", lang, method=method_label, slice_number=slice_number))}</span>'
                        )
                        if result is None:
                            st.html(f'<div class="tile-empty">{escape(empty_message)}</div>')
                            if param_badge:
                                result_caption += f'<span class="tile-pill">{escape(param_badge)}</span>'
                        else:
                            st.image(result, width="stretch", output_format="PNG" if regions or bilateral is not None else "auto")
                            result_caption += f'<span class="mono is-accent">{escape(param_badge)}</span>'
                        st.html(f'<div class="tile-caption">{result_caption}</div>')
                        if regions:
                            processing_ui.render_component_areas(regions, lang)

                processing_ui.render_save(
                    current_user, case, viewer_status, ct_slice, slice_number, method,
                    processing_parameters, original_bytes, result, lang,
                )
        if canny_panel is None:
            processing_ui.render_history(current_user, case, lang)

    with st.container(border=True, key="card_roi", gap="medium"):
        with st.container(horizontal=True, vertical_alignment="center"):
            st.html(
                section_heading(
                    "03",
                    t("sec_03_title", lang),
                    t("sec_03_desc", lang),
                    "section-roi",
                ),
                width="stretch",
            )
            roi_enabled = st.toggle(
                t("toggle_roi", lang),
                key=f"show_roi_{viewer_id}",
                disabled=original_bytes is None or not can(current_user, REVIEW),
            ) and can(current_user, REVIEW)

        saved_bounds = roi_by_slice.get(roi_key)
        bounds = saved_bounds
        if original_bytes is not None and (roi_enabled or saved_bounds is not None):
            with Image.open(BytesIO(original_bytes)) as image:
                source = image.convert("RGB")
            gray = np.array(source.convert("L"))

        if original_bytes is None:
            st.html(f'<div class="notice">{escape(t("need_slice_image", lang))}</div>')
        elif roi_enabled:
            height, width = gray.shape
            mode_key = f"roi_mode_{viewer_id}"
            st.session_state.setdefault(mode_key, ROI_MODES[0])
            active_mode = st.session_state.get(mode_key) or ROI_MODES[0]

            roi_controls = st.container(horizontal=True, vertical_alignment="center", gap="medium")
            with roi_controls:
                st.segmented_control(
                    t("roi_mode_label", lang),
                    ROI_MODES,
                    format_func=lambda item: label_roi_mode(item, lang),
                    key=mode_key,
                    on_change=keep_choice,
                    args=(mode_key, ROI_MODES[0]),
                    label_visibility="collapsed",
                )
                st.button(
                    t("roi_reset_btn", lang),
                    key=f"reset_roi_{roi_key}",
                    icon=":material/restart_alt:",
                    type="secondary",
                    on_click=reset_slice_roi,
                    args=(roi_key,),
                    disabled=(saved_bounds is None and active_mode == "영상에서 드래그"),
                )

            mode = st.session_state.get(mode_key) or ROI_MODES[0]
            preview_column, stats_column = st.columns([1, 1.25], gap="large")

            if mode == "좌표 슬라이더":
                x_key = f"roi_x_{roi_key}"
                y_key = f"roi_y_{roi_key}"
                default_x = saved_bounds[:2] if saved_bounds else (width // 4, width - width // 4)
                default_y = saved_bounds[2:] if saved_bounds else (height // 4, height - height // 4)
                st.session_state.setdefault(x_key, default_x)
                st.session_state.setdefault(y_key, default_y)
                x0, x1 = preview_column.slider(t("roi_x_range", lang), 0, width, key=x_key)
                y0, y1 = preview_column.slider(t("roi_y_range", lang), 0, height, key=y_key)
                raw_bounds = x0, x1, y0, y1

            roi_preview = preview_column.container(key="tile_roi")
            if mode == "영상에서 드래그":
                drag_rev = st.session_state.get(f"roi_drag_rev_{roi_key}", 0)
                with roi_preview:
                    raw_bounds = select_roi_by_drag(
                        source,
                        f"{roi_key}_{drag_rev}",
                        saved_bounds=saved_bounds,
                    )

            bounds = normalize_roi_bounds(raw_bounds, width, height)
            if raw_bounds is None:
                bounds = saved_bounds
            elif bounds is not None and can(current_user, REVIEW):
                roi_by_slice[roi_key] = bounds

            if mode == "영상에서 드래그":
                with roi_preview:
                    if bounds is not None:
                        bx0, bx1, by0, by1 = bounds
                        st.html(
                            '<div class="roi-hud-wrap">'
                            f'<span class="roi-hud-pill">{escape(t("roi_hud_coords", lang, x0=bx0, x1=bx1 - 1, y0=by0, y1=by1 - 1))}</span>'
                            "</div>"
                            f'<div class="tile-caption"><span>{escape(t("roi_drag_hint_saved", lang))}</span></div>'
                        )
                    else:
                        st.html(
                            f'<div class="tile-caption"><span>{escape(t("roi_drag_caption", lang))}</span></div>'
                        )

            if bounds is None and raw_bounds is None:
                stats_column.html(f'<div class="notice">{escape(t("roi_prompt", lang))}</div>')
            elif bounds is None:
                stats_column.html(
                    f'<div class="notice is-warning">{escape(t("roi_min_warning", lang))}</div>'
                )
            with stats_column:
                ai_mask = ai_segmentation_ui.render_ai_contour(
                    roi_controls, roi_key=roi_key, bounds=bounds, gray=gray,
                    original_bytes=original_bytes, slice_number=slice_number, lang=lang,
                    pixel_spacing_mm=ct_slice.pixel_spacing_mm if ct_slice else None,
                    reference_mask=tumor_mask,
                )
        if original_bytes is not None and bounds is not None:
            spacing = ct_slice.pixel_spacing_mm if ct_slice else None
            roi, counts = summarize_roi(gray, bounds, spacing)
            summary["roi"] = roi
            if roi_enabled:
                x0, x1, y0, y1 = bounds
                roi_mean = roi["mean_brightness"]
                pixel_count = roi["pixel_count"]

                if mode == "좌표 슬라이더":
                    preview = draw_roi_overlay(source, bounds)
                    with roi_preview:
                        st.image(preview, width="stretch")
                        st.html(
                            '<div class="roi-hud-wrap">'
                            f'<span class="roi-hud-pill">{escape(t("roi_hud_coords", lang, x0=x0, x1=x1 - 1, y0=y0, y1=y1 - 1))}</span>'
                            "</div>"
                            '<div class="tile-caption">'
                            f'<span>{escape(t("roi_selected_caption", lang, slice_number=slice_number))}</span>'
                            "</div>"
                        )

                if bilateral is not None:
                    render_bilateral_roi(original, bilateral, bounds, lang)
                histogram = pd.DataFrame({"brightness": np.arange(256), "pixels": counts})
                bars = (
                    alt.Chart(histogram)
                    .mark_area(interpolate="step-after", color=CHART_BAR, opacity=0.90)
                    .encode(
                        x=alt.X(
                            "brightness:Q",
                            title=t("axis_brightness", lang),
                            scale=alt.Scale(domain=[0, 255], nice=False),
                            axis=alt.Axis(values=[0, 64, 128, 192, 255], grid=False),
                        ),
                        y=alt.Y(
                            "pixels:Q",
                            title=t("axis_pixels", lang),
                            axis=alt.Axis(grid=True, tickCount=4, tickMinStep=1),
                        ),
                        tooltip=[
                            alt.Tooltip("brightness:Q", title=t("tooltip_brightness", lang)),
                            alt.Tooltip("pixels:Q", title=t("tooltip_pixels", lang)),
                        ],
                    )
                )
                mean_rule = (
                    alt.Chart(alt.Data(values=[{"mean": roi_mean}]))
                    .mark_rule(color=INK, strokeDash=[4, 3], strokeWidth=1.5)
                    .encode(x="mean:Q")
                )

                if roi["area_mm2"] is not None:
                    third_label = t("roi_kpi_area", lang)
                    third_val = f'{roi["area_mm2"]:,.0f}<span class="roi-kpi-unit">mm²</span>'
                else:
                    third_label = t("roi_kpi_pixels", lang)
                    third_val = f'{pixel_count:,}<span class="roi-kpi-unit">px</span>'

                histogram_parent = st if ai_mask is not None else stats_column
                with histogram_parent.container(border=True, key="card_histogram", gap="small"):
                    st.html(
                        '<div class="roi-kpi-grid">'
                        '<div class="roi-kpi-cell">'
                        f'<span class="roi-kpi-label">{escape(t("roi_kpi_mean", lang))}</span>'
                        f'<span class="roi-kpi-val">{roi_mean:.1f}<span class="roi-kpi-unit">/255</span></span>'
                        "</div>"
                        '<div class="roi-kpi-cell">'
                        f'<span class="roi-kpi-label">{escape(t("roi_kpi_size", lang))}</span>'
                        f'<span class="roi-kpi-val">{x1 - x0} × {y1 - y0}<span class="roi-kpi-unit">px</span></span>'
                        "</div>"
                        '<div class="roi-kpi-cell">'
                        f'<span class="roi-kpi-label">{escape(third_label)}</span>'
                        f'<span class="roi-kpi-val">{third_val}</span>'
                        "</div>"
                        "</div>"
                        '<div class="roi-chart-heading">'
                        f'<strong>{escape(t("roi_hist_heading", lang))}</strong>'
                        f'<span class="roi-mean-legend">{escape(t("roi_mean_legend", lang))} {roi_mean:.1f}</span>'
                        "</div>"
                    )
                    st.altair_chart(
                        chart_axis_style(alt.layer(bars, mean_rule).properties(height=156)),
                        theme=None,
                        width="stretch",
                    )
                    with st.expander(t("roi_details_expander", lang)):
                        st.caption(
                            t("roi_bounds_caption", lang, x0=x0, x1=x1 - 1, y0=y0, y1=y1 - 1)
                        )
                        st.caption(t("roi_pixel_total", lang, count=pixel_count))
                        if roi["area_mm2"] is not None:
                            st.caption(t("roi_area_caption", lang, area=roi["area_mm2"]))

    if canny_panel is not None:
        comparison_slot, history_slot = canny_panel
        with comparison_slot:
            original_roi_bytes, result, processing_parameters = processing_canny_ui.render_comparison(
                original, original_bytes, bounds, tumor_mask, processing_parameters, slice_number, lang,
            )
        with history_slot:
            processing_ui.render_save(
                current_user, case, viewer_status, ct_slice, slice_number, method,
                processing_parameters, original_roi_bytes, result, lang,
            )
            processing_ui.render_history(current_user, case, lang)

    with st.container(border=True, key="card_measurement_summary", gap="medium"):
        selected_by_case = st.session_state.setdefault("review_measurements", {})
        has_values = any(summary[key] is not None for key in ("roi", "tumor_area_cm2", "tumor_volume_ml"))
        with st.container(horizontal=True, vertical_alignment="center", gap="medium"):
            st.html(
                section_heading(
                    "04",
                    t("sec_04_title", lang),
                    t("sec_04_desc", lang),
                    "section-summary",
                ),
                width="stretch",
            )
            if st.button(
                t("select_measurement_btn", lang),
                key=f"select_measurement_{viewer_id}",
                type="primary" if selected_by_case.get(viewer_id) is None else "secondary",
                icon=":material/bookmark_added:" if selected_by_case.get(viewer_id) is not None else ":material/bookmark_add:",
                disabled=original_bytes is None or not has_values or not can(current_user, REVIEW),
            ):
                if auth_ui.require_permission(REVIEW) is not None:
                    selected_by_case[viewer_id] = deepcopy(summary)

        render_measurement_values(summary, lang=lang)
        if original_bytes is None:
            st.caption(t("summary_need_image", lang))

        selected = selected_by_case.get(viewer_id)
        if selected is not None:
            st.html(
                '<div class="summary-saved-row">'
                f'<span class="summary-saved-pill">✓ {escape(t("summary_saved_badge", lang, slice_number=selected["slice_number"]))}</span>'
                "</div>"
            )
            with st.expander(
                t("saved_measurement_expander", lang, slice_number=selected["slice_number"])
            ):
                render_measurement_values(selected, lang=lang)

    workflow_ui.render_history(current_user, viewer_id, lang)

    case_notes = review_ui.render_review_notes(
        current_user, viewer_id, slice_number, slice_key, total_slices,
        section_heading("05", t("sec_05_title", lang), t("sec_05_desc", lang), "section-memo"),
        render_measurement_values, dicom_slices, uploaded_slices, case_images, MOCK_CT_DIR, lang,
        review_status=viewer_status,
    )

    report_ui.render_report(
        current_user, viewer_id, viewer_status, saved_report, areas_cm2,
        measurement.volume_ml if measurement is not None else None,
        total_slices, dicom_slices[0].series_instance_uid if dicom_slices else None,
        case_notes, lang, revision=case.get('review_revision', 0),
    )

    quick_roi = summary.get("roi")
    if quick_roi is not None:
        _qb = quick_roi["bounds"]
        quick_roi_html = (
            '<div class="quick-roi-line">'
            f'{escape(t("quick_roi_value", lang, mean=quick_roi["mean_brightness"], w=_qb["x1"] - _qb["x0"], h=_qb["y1"] - _qb["y0"]))}'
            "</div>"
        )
    else:
        quick_roi_html = (
            f'<div class="quick-roi-line is-empty">{escape(t("quick_roi_empty", lang))}</div>'
        )

    if case_notes is None:
        quick_memo_html = '<span class="caption">' + ("검토 기록 조회 실패" if lang == LANG_KO else "Could not load review notes") + "</span>"
    elif case_notes:
        recent_items = "".join(
            "<li>"
            f'<span class="quick-memo-tag">#{saved_note["slice_number"]}</span>'
            f'<span class="quick-memo-text">{escape(saved_note["text"])}</span>'
            "</li>"
            for saved_note in list(reversed(case_notes))[:2]
        )
        quick_memo_html = f'<ul class="quick-memo-list">{recent_items}</ul>'
    else:
        quick_memo_html = f'<span class="caption">{escape(t("quick_memo_empty", lang))}</span>'

    quick_card_slot.html(
        '<div class="quick-card">'
        f'<span class="overline">{escape(t("quick_metrics_overline", lang))}</span>'
        f"{quick_roi_html}"
        f"{quick_memo_html}"
        '<div class="quick-card-links">'
        f'<a href="#section-roi">{escape(t("quick_open_roi", lang))} →</a>'
        f'<a href="#section-memo">{escape(t("quick_open_memo", lang))} →</a>'
        "</div>"
        "</div>"
    )

    render_floating_dock("viewer", has_selected=True)


viewer_case_id = st.session_state.get("viewer_case_id")
if viewer_case_id in cases and not cases[viewer_case_id].get("deletion_pending"):
    render_viewer(viewer_case_id)
else:
    st.session_state.pop("viewer_case_id", None)
    render_case_list()
