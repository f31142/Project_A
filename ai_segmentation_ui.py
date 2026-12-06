"""선택한 CT 단면에서 LiteMedSAM을 실행하고 추정 윤곽을 표시합니다."""

from hashlib import sha256
from pathlib import Path
from pickle import UnpicklingError

import streamlit as st

import auth_ui
from ai_segmentation import (
    configured_checkpoint, dice_score, load_litemedsam, measure_mask_area, predict_slice_mask,
    reference_region_for_roi,
)
from dicom_ct import render_ct_contour_png
from i18n import t
from permissions import REVIEW

RESULT_KEY = "ai_slice_result"
AI_CONTOUR_COLOR = "#FFB347"


@st.cache_resource(show_spinner=False, max_entries=1)
def _model(checkpoint_path: Path):
    return load_litemedsam(checkpoint_path)


def render_ai_contour(
    controls, *, roi_key, bounds, gray, original_bytes, slice_number, lang, pixel_spacing_mm=None,
    reference_mask=None,
):
    """ROI 도구 모음에서 실행하고, 현재 열에 표시한 마스크를 반환합니다."""
    selection = (roi_key, sha256(original_bytes).digest(), bounds)
    result = st.session_state.get(RESULT_KEY)
    if result is not None and result["selection"] != selection:
        st.session_state.pop(RESULT_KEY)
        result = None

    if controls.button(
        t("ai_contour_run", lang),
        key=f"ai_predict_{roi_key}",
        icon=":material/center_focus_strong:",
        type="primary",
        disabled=bounds is None,
    ):
        if auth_ui.require_permission(REVIEW) is None:
            return
        st.session_state.pop(RESULT_KEY, None)
        try:
            with st.spinner(t("ai_contour_running", lang)):
                model = _model(configured_checkpoint())
                mask = predict_slice_mask(model, gray, bounds)
        except FileNotFoundError:
            st.warning(t("ai_contour_weights_missing", lang))
            return
        except ImportError:
            st.warning(t("ai_contour_deps_missing", lang))
            return
        except (OSError, RuntimeError, ValueError, EOFError, UnpicklingError):
            st.error(t("ai_contour_failed", lang))
            return
        result = {"selection": selection, "mask": mask}
        st.session_state[RESULT_KEY] = result

    if result is None:
        return
    return render_mask_result(
        result["mask"], original_bytes=original_bytes, slice_number=slice_number,
        pixel_spacing_mm=pixel_spacing_mm, lang=lang, roi_key=roi_key,
        bounds=bounds, reference_mask=reference_mask,
    )


def _show_area(column, area_label, pixel_label, pixels, area, lang):
    if area is None:
        column.metric(t(pixel_label, lang), f"{pixels:,} px")
    else:
        column.metric(t(area_label, lang), f"{area:.2f} cm²")
        column.caption(t("mask_pixel_count", lang, count=pixels))


def render_mask_result(
    mask, *, original_bytes, slice_number, pixel_spacing_mm, lang, roi_key, bounds, reference_mask=None,
):
    """현재 단면에서 AI 면적을 표시하고 대응하는 SEG 영역과 비교합니다."""
    pixels, area = measure_mask_area(mask, pixel_spacing_mm)
    has_reference = (
        reference_mask is not None and reference_mask.shape == mask.shape and reference_mask.any()
    )
    compare = has_reference and st.toggle(
        t("ai_compare_seg", lang), value=True, key=f"ai_compare_{roi_key}",
    )
    target = reference_region_for_roi(reference_mask, bounds) if compare else None
    if target is not None:
        ai_column, seg_column = st.columns(2)
        _show_area(ai_column, "ai_mask_area", "ai_mask_pixels", pixels, area, lang)
        ref_pixels, ref_area = measure_mask_area(target, pixel_spacing_mm)
        _show_area(seg_column, "seg_mask_area", "seg_mask_pixels", ref_pixels, ref_area, lang)
        difference = (
            f"{area - ref_area:+.2f} cm²" if area is not None else f"{pixels - ref_pixels:+,} px"
        )
        diff_column, dice_column = st.columns(2)
        diff_column.metric(t("ai_seg_difference", lang), difference)
        dice_column.metric(t("ai_seg_dice", lang), f"{dice_score(mask, target):.3f}",
                           help=t("ai_seg_dice_help", lang))
    else:
        _show_area(st, "ai_mask_area", "ai_mask_pixels", pixels, area, lang)

    if not pixels:
        st.info(t("ai_contour_empty", lang))
    if pixels or compare:
        displayed_reference = target if target is not None else reference_mask
        overlay = render_ct_contour_png(
            original_bytes, mask, color=AI_CONTOUR_COLOR,
            reference_mask=displayed_reference if compare else None,
        )
        caption_key = "ai_seg_contours" if compare else "ai_contour_caption"
        with st.container(key="tile_ai_contour"):
            st.image(overlay, caption=t(caption_key, lang, slice_number=slice_number),
                     width="stretch", output_format="PNG")
    if compare and target is None:
        st.caption(t("ai_seg_select_one", lang))
    elif not has_reference:
        st.caption(t("ai_seg_unavailable", lang))
    return mask if pixels or compare else None
