"""간 CT 단면 분석에 사용할 사전학습 LiteMedSAM을 불러옵니다."""

from pathlib import Path

import numpy as np

from roi_analysis import normalize_roi_bounds


DEFAULT_CHECKPOINT = Path(__file__).resolve().parent / "models" / "lite_medsam.pth"


def load_litemedsam(checkpoint_path: str | Path = DEFAULT_CHECKPOINT):
    """공식 가중치를 적용한 CPU 모델을 추론 모드로 반환합니다."""
    checkpoint_path = Path(checkpoint_path)
    if not checkpoint_path.is_file():
        raise FileNotFoundError(
            f"LiteMedSAM 가중치를 찾을 수 없어요: {checkpoint_path}\n"
            "README의 'LiteMedSAM 로딩 확인' 절을 참고하세요."
        )

    import torch
    from segment_anything.modeling import MaskDecoder, PromptEncoder, Sam, TwoWayTransformer

    from third_party.litemedsam.tiny_vit_sam import TinyViT

    # 공식 LiteMedSAM이 학습된 구조입니다. 순서대로 CT, 박스 좌표, 마스크를 담당합니다.
    image_encoder = TinyViT(
        img_size=256,
        in_chans=3,
        embed_dims=[64, 128, 160, 320],
        depths=[2, 2, 6, 2],
        num_heads=[2, 4, 5, 10],
        window_sizes=[7, 7, 14, 7],
        drop_path_rate=0.0,
        layer_lr_decay=0.8,
    )
    prompt_encoder = PromptEncoder(
        embed_dim=256,
        image_embedding_size=(64, 64),
        input_image_size=(256, 256),
        mask_in_chans=16,
    )
    mask_decoder = MaskDecoder(
        transformer_dim=256,
        transformer=TwoWayTransformer(depth=2, embedding_dim=256, num_heads=8, mlp_dim=2048),
        num_multimask_outputs=3,
        iou_head_depth=3,
        iou_head_hidden_dim=256,
    )
    model = Sam(
        image_encoder=image_encoder,
        prompt_encoder=prompt_encoder,
        mask_decoder=mask_decoder,
        # LiteMedSAM의 입력은 미리 0~1로 정규화하므로 여기서는 그대로 받습니다.
        pixel_mean=[0.0, 0.0, 0.0],
        pixel_std=[1.0, 1.0, 1.0],
    )
    weights = torch.load(checkpoint_path, map_location="cpu", weights_only=True)
    model.load_state_dict(weights, strict=True)
    model.requires_grad_(False)
    return model.eval()


def predict_slice_mask(
    model, gray: np.ndarray, bounds: tuple[float, float, float, float]
) -> np.ndarray:
    """CT 단면과 드래그한 ROI를 받아 원본 크기의 불리언 마스크를 반환합니다.

    gray는 뷰어에서 윤곽을 그리기 전의 2차원 흑백 영상(uint8)입니다.
    bounds는 뷰어와 같은 (x0, x1, y0, y1) 순서이며 오른쪽·아래쪽 끝은 제외합니다.
    """
    gray = np.asarray(gray)
    if gray.ndim != 2 or gray.size == 0 or gray.dtype != np.uint8:
        raise ValueError("CT 한 장의 표시용 흑백 픽셀(uint8)이 필요해요.")

    height, width = gray.shape
    coordinates = np.asarray(bounds)
    if (
        coordinates.shape != (4,)
        or coordinates.dtype.kind not in "iuf"
        or not np.isfinite(coordinates).all()
    ):
        raise ValueError("ROI에는 유한한 숫자 좌표 네 개가 필요해요.")
    roi = normalize_roi_bounds(coordinates, width, height)
    if roi is None:
        raise ValueError("영상 안에서 가로와 세로가 있는 ROI를 선택해 주세요.")
    left, right, top, bottom = roi

    import cv2
    import torch

    # 긴 변을 모델 입력 크기(256)에 맞추고, 밝기를 0~1로 정규화합니다.
    scale = model.image_encoder.img_size / max(height, width)
    new_height = max(1, int(height * scale + 0.5))
    new_width = max(1, int(width * scale + 0.5))
    resized = cv2.resize(gray, (new_width, new_height), interpolation=cv2.INTER_AREA)
    pixels = resized.astype(np.float32)
    pixels -= pixels.min()
    pixels /= max(float(pixels.max()), 1.0)
    image = torch.from_numpy(pixels).unsqueeze(0).expand(3, -1, -1)

    # 모델은 (왼쪽, 위, 오른쪽, 아래) 순서의 꼭짓점을 축소된 영상 좌표로 받습니다.
    scale_x, scale_y = new_width / width, new_height / height
    box = [left * scale_x, top * scale_y, right * scale_x, bottom * scale_y]
    sample = {
        "image": image.to(model.device),
        "boxes": torch.tensor([box], dtype=torch.float32, device=model.device),
        "original_size": (height, width),
    }
    # Sam이 오른쪽·아래에 여백을 붙이고, 추론 후 여백을 제거해 원본 크기로 복원합니다.
    with torch.inference_mode():
        prediction = model([sample], multimask_output=False)[0]
    return prediction["masks"][0, 0].cpu().numpy()


if __name__ == "__main__":
    model = load_litemedsam()
    print(f"LiteMedSAM 로딩 완료 ({model.device}, 추론 모드)")
