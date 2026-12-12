"""Canny 설정과 ROI 비교 화면을 기존 영상처리 이력에 연결합니다."""

from html import escape
from io import BytesIO

import cv2
import numpy as np
import streamlit as st
from PIL import Image

from i18n import label_method, t
from processing_canny import compare_canny_roi


ENLARGE_TARGET = 1024  # 확대 표시할 때 긴 변의 목표 픽셀 수
ENLARGE_MAX_SCALE = 8


def _enlarge(image):
    """경계선 픽셀이 흐려지지 않도록 최근접 보간으로 정수배 확대합니다."""
    height, width = image.shape[:2]
    scale = min(ENLARGE_MAX_SCALE, max(1, ENLARGE_TARGET // max(height, width)))
    if scale == 1:
        return image
    return np.repeat(np.repeat(image, scale, axis=0), scale, axis=1)


def render_controls(case_id, tumor_mask, lang):
    # 위젯이 숨겨져도 케이스별 설정을 유지하되, 위젯 키에 값을 직접
    # 다시 대입하지 않습니다. 기본값과 Session State의 중복 지정 경고를 방지합니다.
    settings_key = f"b_canny_settings_{case_id}"
    settings = st.session_state.get(settings_key, {})
    low, high = st.slider(
        t("canny_thresh", lang), 0, 255, settings.get("threshold", (50, 150)),
        key=f"b_canny_threshold_{case_id}",
    )
    show_canny = st.toggle(
        t("canny_show_edges", lang), value=settings.get("show_canny", True),
        key=f"b_canny_edges_{case_id}",
    )
    has_seg = tumor_mask is not None and bool(np.any(tumor_mask))
    seg_requested = st.toggle(
        t("canny_show_seg", lang), value=settings.get("seg_requested", True),
        key=f"b_canny_seg_{case_id}", disabled=not has_seg,
    )
    # SEG가 없는 단면에서도 사용자가 선택한 표시 설정 자체는 보존합니다.
    st.session_state[settings_key] = {
        "threshold": (low, high),
        "show_canny": show_canny,
        "seg_requested": seg_requested,
    }
    st.caption(t("canny_legend", lang))
    if not has_seg:
        st.caption(t("canny_seg_unavailable", lang))
    return {
        "low_threshold": low,
        "high_threshold": high,
        "show_canny": show_canny,
        "show_seg": seg_requested and has_seg,
    }


def render_comparison(original, original_bytes, bounds, tumor_mask, parameters, slice_number, lang):
    """교체된 ROI까지 반영해 화면을 그리고, 저장할 동일한 영상 쌍과 설정을 돌려줍니다."""
    notice = t("canny_roi_prompt", lang)
    try:
        preview = compare_canny_roi(original, bounds, tumor_mask=tumor_mask, **parameters)
    except (ValueError, cv2.error):
        preview = None
        notice = t("canny_invalid", lang)

    original_image = original
    result = None
    save_parameters = dict(parameters)
    suffix = ""

    if preview is not None:
        bounds, original_image, result = preview
        x0, x1, y0, y1 = bounds
        save_parameters.update(roi_x0=x0, roi_x1=x1, roi_y0=y0, roi_y1=y1)
        buffer = BytesIO()
        Image.fromarray(original_image).save(buffer, format="PNG")
        original_bytes = buffer.getvalue()
        suffix = " · ROI"

    # 가로로 좁은 ROI도 원래 비율로 표시하고, 지나치게 높아지지 않도록 합니다.
    height, width = original_image.shape[:2]
    display_width = max(1, round(512 * width / max(height, width)))
    # 작은 ROI는 픽셀 자체가 작아 화면·전체화면에서 작게 보이므로 정수배로 키워 표시합니다.
    # 저장하는 PNG(original_bytes, result)는 원래 해상도를 유지합니다.
    original_view = _enlarge(original_image)
    result_view = None if result is None else _enlarge(result)
    original_caption = t("tile_original", lang, slice_number=slice_number) + suffix
    result_caption = t(
        "tile_result", lang, method=label_method("Canny 경계 검출", lang),
        slice_number=slice_number,
    ) + suffix
    badge = f'{parameters["low_threshold"]}–{parameters["high_threshold"]}'

    left, right = st.columns(2, gap="medium")
    with left.container(key="tile_original"):
        st.image(original_view, width=display_width, output_format="PNG")
        st.html(f'<div class="tile-caption"><span>{escape(original_caption)}</span></div>')
    with right.container(key="tile_result"):
        if result is None:
            st.html(f'<div class="tile-empty">{escape(notice)}</div>')
        else:
            st.image(result_view, width=display_width, output_format="PNG")
        st.html(
            f'<div class="tile-caption"><span>{escape(result_caption)}</span>'
            f'<span class="mono is-accent">{escape(badge)}</span></div>'
        )
    if preview is not None:
        st.caption(t("roi_bounds_caption", lang, x0=x0, x1=x1 - 1, y0=y0, y1=y1 - 1))

    return original_bytes, result, save_parameters
