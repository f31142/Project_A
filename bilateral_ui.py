"""Bilateral ROI visual comparison; existing ROI selection is reused."""
from PIL import Image
from processing_bilateral import roi_pair, roi_hu_stats


def render_bilateral_roi(original_rgb, bilateral, bounds, lang):
    import streamlit as st

    ko = lang == "ko"
    a, b = roi_pair(original_rgb, bilateral.display_rgb, bounds)
    h, w = a.shape[:2]
    # Use one common nearest-neighbour magnification to expose pixel structure.
    scale = min(4, max(1, 512 // max(h, w)))
    size = (w * scale, h * scale)
    st.markdown("#### " + ("양방향 필터 ROI 확대 비교" if ko else "Bilateral filter ROI comparison"))
    left, right = st.columns(2)
    for col, image, label in (
        (left, a, "원본 ROI" if ko else "Original ROI"),
        (right, b, "필터 적용 ROI" if ko else "Filtered ROI"),
    ):
        enlarged = Image.fromarray(image).resize(size, Image.Resampling.NEAREST)
        col.image(enlarged, caption=label, width="stretch", output_format="PNG")
    st.caption(f"ROI: {w} × {h} px | " + (f"동일 확대 ×{scale} (화면 너비에 맞춤)" if ko else f"Same enlargement ×{scale} (fit to screen)"))
    values = roi_hu_stats(bilateral.original_hu, bilateral.filtered_hu, bounds)
    left, right = st.columns(2)
    left.metric("원본 평균 / 표준편차" if ko else "Original mean / SD", f"{values['mean_before']:.1f} / {values['std_before']:.1f} HU")
    right.metric("처리 평균 / 표준편차" if ko else "Filtered mean / SD", f"{values['mean_after']:.1f} / {values['std_after']:.1f} HU")
    st.caption("표준편차는 균질한 간 조직 ROI에서만 노이즈의 근사 지표입니다. 혈관 경계를 포함하면 조직 간 차이도 반영합니다. 교육용 비교이며 임상 검증을 거치지 않았습니다." if ko else "SD approximates noise only in homogeneous tissue; vessel boundaries also contribute to variation. Educational comparison, not clinically validated.")
