"""선택한 CT 단면에서 LiteMedSAM을 실행하고 추정 윤곽을 표시합니다."""

from hashlib import sha256
from pickle import UnpicklingError

import streamlit as st

import auth_ui
from ai_segmentation import load_litemedsam, predict_slice_mask
from dicom_ct import render_ct_contour_png
from i18n import t
from permissions import REVIEW

RESULT_KEY = "ai_slice_result"
AI_CONTOUR_COLOR = "#FFB347"


@st.cache_resource(show_spinner=False)
def _model():
    return load_litemedsam()


def render_ai_contour(controls, *, roi_key, bounds, gray, original_bytes, slice_number, lang):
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
                mask = predict_slice_mask(_model(), gray, bounds)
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
    mask = result["mask"]
    if not mask.any():
        st.info(t("ai_contour_empty", lang))
        return

    overlay = render_ct_contour_png(original_bytes, mask, color=AI_CONTOUR_COLOR)
    with st.container(key="tile_ai_contour"):
        st.image(
            overlay, caption=t("ai_contour_caption", lang, slice_number=slice_number),
            width="stretch", output_format="PNG",
        )
    return mask
