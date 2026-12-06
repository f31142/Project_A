"""간 CT 단면 분석에 사용할 사전학습 LiteMedSAM을 불러옵니다."""

from pathlib import Path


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


if __name__ == "__main__":
    model = load_litemedsam()
    print(f"LiteMedSAM 로딩 완료 ({model.device}, 추론 모드)")
