# Project_A

Python과 Streamlit으로 만든 교육용 간 CT PACS입니다. 케이스별 DICOM CT와 SEG를 등록하고, 종양의 단면별 면적과 전체 부피를 확인할 수 있습니다. 검토자는 CLAHE 대비 보정, HU 기반 양방향 필터, Canny 경계 검출, 2D 연결 성분 분석과 ROI 분석을 사용하고 메모·요약 리포트·처리 이력을 남길 수 있습니다. LiteMedSAM으로 관심 부위의 윤곽을 추정하고 기존 SEG와 비교할 수 있습니다.

## 로컬 실행

### 1. 준비물과 Firebase 설정

1. `uv`와 Firebase 프로젝트를 준비합니다. 아래 실행 명령은 Python 3.12를 사용합니다.
2. [설정 예제](.streamlit/secrets.toml.example)를 `.streamlit/secrets.toml`로 복사합니다. `[firebase]`에 Firestore 접근에 사용할 서비스 계정 정보, `[firebase_auth]`에 같은 프로젝트의 Web API 키를 설정합니다. 영상 저장 위치는 `[storage]`의 `root` 또는 환경 변수 `CASE_STORAGE_ROOT`로 지정할 수 있습니다.
3. Firebase Authentication에서 이메일·비밀번호 로그인을 준비하고 등록자와 검토자 계정을 만듭니다. 각 계정의 UID에 대응하는 Cloud Firestore 문서 `users/{uid}`에 `active`를 불리언 `true`로, `role`을 문자열 `registrar` 또는 `reviewer`로 설정합니다.

팀에서 제공한 Firebase 프로젝트와 테스트 계정을 쓴다면 전달받은 설정을 사용합니다. 서비스 계정 키와 비밀번호는 로컬 설정과 LMS 제출란 등 접근이 제한된 곳에서 관리합니다.

### 2. 앱 실행

저장소 폴더에서 다음 명령을 실행하고 터미널에 표시된 로컬 주소를 엽니다. AI 윤곽 추정까지 시연할 때는 [LiteMedSAM 로딩 확인](#litemedsam-로딩-확인)의 가중치 준비와 AI 포함 실행 명령을 사용합니다.

```bash
uv run --no-project --managed-python --python 3.12 --with-requirements requirements.txt python -B -m streamlit run app.py
```

### 3. 시연 케이스 등록

데이터는 교육용 공개 비식별 [HCC-TACE-Seg](https://doi.org/10.7937/TCIA.5FNA-0924) 자료를 사용합니다. 배포처는 The Cancer Imaging Archive이며 이용 조건은 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)입니다.

아래 뷰어 예시에는 `HCC_004`의 다음 CT 시리즈와 같은 검사 폴더의 `300-Segmentation-39561/`에 있는 대응 DICOM SEG를 사용합니다.

```text
hcc_tace_seg/HCC_004/1997-10-06-LIVER_PELVIS-14785/5-Recon 3_ LIVER 3 PHASE (AP)-40661/
```

1. 등록자 계정으로 로그인하고 **케이스 등록**을 엽니다. 신규 Firestore의 케이스 목록은 등록 전까지 비어 있습니다.
2. 케이스 ID와 검사 종류를 입력하고 한 CT 시리즈의 `.dcm` 파일을 함께 올립니다. 종양 윤곽·부피·2D 연결 성분 분석 또는 AI와 SEG의 비교를 확인하려면 같은 시리즈에 대응하는 DICOM SEG도 함께 올립니다.
3. 등록 화면에서 검토 담당자를 지정하고 저장합니다. 로그아웃한 뒤 배정된 검토자 계정으로 로그인해 목록에서 등록한 케이스를 엽니다. 이미 등록된 시연 케이스가 있다면 그 케이스를 배정받아 사용할 수 있습니다.

### 4. 로컬 CT 뷰어 실행 확인

1. 케이스 목록에서 `HCC_004`를 선택하고 **뷰어 열기**를 누릅니다. 영상 위에 **DICOM CT**가 표시되는지 확인하고 기존 슬라이더로 **1 / 79**와 **79 / 79**를 엽니다.
2. 마우스 버튼을 누른 채 슬라이더를 움직여 단면 번호와 CT 미리보기가 함께 바뀌는지 확인합니다. 마우스를 놓으면 선택한 단면이 원래 해상도로 표시되고 비교·ROI·메모가 그 단면에 맞춰집니다.
3. 기본 배율 100%에서 **− 축소**를 눌러 75%, 50%로 줄입니다. **초기화**를 누르면 현재 단면이 중앙에 100%로 표시됩니다. **+ 확대**로 키운 영상을 드래그한 뒤, 단면을 넘기거나 같은 케이스를 다시 열어도 배율과 위치가 이어지는지 확인합니다.
4. **비교 열기**를 켜고 단면을 넘깁니다. 원본과 처리 결과 아래에 같은 단면 번호가 표시되는지 확인합니다.
5. 슬라이더로 `HCC_004`의 41번 단면을 선택하고 **종양 윤곽**을 켭니다. 민트색 윤곽은 `HCC_004`의 28~53번 단면에 표시됩니다. 27번이나 54번에서도 토글을 켠 채 단면을 탐색할 수 있습니다.
6. 영상 아래 면적 그래프에서 41번 막대를 누릅니다. 뷰어가 같은 단면을 열고 오른쪽 카드에서 단면 면적 31.9 cm²와 전체 종양 부피 154.8 mL를 확인할 수 있습니다.

지원 형식은 단일 프레임 CT DICOM(`.dcm`) 시리즈입니다. 촬영 위치와 방향을 기준으로 단면을 정렬합니다. 화면은 HU로 변환한 뒤 팀 설계안의 −125~225 HU 범위로 표시하며, 원본 `.dcm`은 읽기만 합니다. 종양 윤곽은 BINARY DICOM SEG의 `Mass` 프레임을 CT 시리즈·단면 UID, 좌표계, 위치, 방향, 픽셀 간격과 영상 크기로 대조한 뒤 겹칩니다.

### A에서 등록한 CT 열기

목록과 뷰어는 `case_ui.load_cases()`가 Firestore 문서에서 만든 `app.py`의 `cases`를 읽습니다. 등록된 케이스의 레코드는 아래 형식입니다.

```python
cases[case_id] = {
    "exam": "치료 전 CT",
    "slice_count": 79,                        # DICOM에서 읽은 실제 단면 수
    "image_ref": "/srv/uploads/cases/HCC_025/20261125T0100_ab12cd34",  # 서버 폴더 절대 경로
    "series_uid": "1.3.6.1.4...",             # DICOM SeriesInstanceUID
    ...
}
```

뷰어는 `image_ref`·`series_uid` 키가 있으면 등록된 CT로 보고 그 폴더를 엽니다. 등록 시 첨부한 DICOM SEG는 `seg_storage_ref`를 기준으로 서버 파일 경로를 확인하고, 뷰어에 `seg_ref`로 전달합니다.

### CT 뷰어에서 분석으로 넘기는 값

`ct_analysis.build_analysis_slices(ct_slices, masks)`가 CT 정렬 순서대로 분석용 단면을 제공합니다.

| 값 | 접근 방법 |
| --- | --- |
| 화면 단면 번호 | `item.slice_no` (1부터 시작) |
| 원본 표시 영상 | `item.display_png()` (윤곽을 합성하기 전 8비트 흑백 PNG) |
| 영상 UID | `item.ct_slice.sop_instance_uid` |
| 정렬된 마스크 | `item.tumor_mask` (CT 픽셀과 대응하는 불리언 배열 또는 `None`) |
| 행·열 픽셀 간격 | `item.ct_slice.pixel_spacing_mm` (mm) |
| 단면 위치 | `item.ct_slice.position_mm` (단면 법선에 투영한 위치, mm) |

`measure_tumor()`는 마스크의 픽셀 수에 행·열 픽셀 간격을 곱해 단면별 `areas_mm2`를 반환합니다. 전체 CT 단면 간격이 일정하면 면적 합계에 그 간격을 곱해 `volume_ml`을 계산합니다. 뷰어는 면적을 cm²로 표시하며, 단면 간격을 확인할 수 없으면 부피 카드에 이유를 표시합니다.

## ROI 분석과 검토용 측정값 선택 (C)

### 등록한 HCC_004로 확인하기

1. 대응 SEG와 함께 등록한 `HCC_004`를 배정된 검토자 계정으로 열고 **검토 시작**을 누릅니다. 아래 수치는 [시연 케이스 등록](#3-시연-케이스-등록)에 적힌 CT 시리즈의 예시입니다.
2. **최대 면적 단면 보기 · 41번**을 누릅니다. **관심 영역(ROI) 분석**에서 **분석 열기**를 켜고 영상 위를 드래그해 사각형을 그립니다. **좌표 슬라이더**로 범위를 지정할 수도 있습니다.
3. **현재 단면 측정 요약**에서 41번 단면의 종양 면적 **31.9 cm²**, 케이스 전체 종양 부피 **154.8 mL**, 선택한 ROI의 픽셀 수와 평균 밝기를 확인합니다.
4. **검토 기록에 사용할 측정값 선택**을 누른 뒤 50번 단면으로 이동합니다. 현재 요약에는 이동한 단면의 면적이 표시됩니다. **검토 기록용 측정값 · 41번 단면**을 펼치면 앞서 선택한 41번의 면적과 ROI를 확인할 수 있습니다.

사각형 ROI는 사용자가 밝기를 살펴보기 위해 선택한 범위입니다. DICOM CT에서 ROI의 실제 면적은 mm²로 표시합니다. 연결된 종양 SEG에서 계산한 단면별 종양 면적과 케이스 전체 종양 부피도 각각 확인할 수 있습니다.

검토용 측정값은 현재 세션에서 케이스별로 한 건씩 보관합니다. 다른 단면으로 이동해도 선택한 값은 유지됩니다. 선택 버튼을 다시 누르면 그 시점의 측정값으로 교체됩니다.

## Canny 경계 검출 (B)

1. 검토자 계정으로 CT를 열고 **관심 영역(ROI) 분석**에서 현재 단면의 사각형 영역을 지정합니다.
2. **원본·처리 비교**의 **비교 열기**를 켜고 **Canny 경계 검출**을 선택합니다. 동일한 ROI의 원본과 경계 표시 결과가 나란히 확대됩니다.
3. 임계값을 변경하고 하늘색 Canny 경계, 노란색 SEG 윤곽을 각각 켜거나 끕니다. 겹친 윤곽 픽셀은 보라색입니다. SEG가 없는 단면에서도 Canny 경계를 볼 수 있습니다.
4. 검토 중인 등록 케이스에서 **영상처리 결과 저장**을 누르면 선택한 ROI의 원본·결과 PNG 쌍, 단면 UID, 임계값, 윤곽 표시 여부 및 원본 픽셀 좌표(`roi_x0`, `roi_x1`, `roi_y0`, `roi_y1`, 끝 좌표 제외)를 이력에 기록합니다.

Canny는 8비트 CT 표시 영상에서 전체 단면의 경계를 계산한 뒤 ROI를 표시합니다. 원본 CT와 SEG, SEG 기반 종양 면적·부피는 기존 측정 흐름을 사용합니다.

## 케이스 등록·저장·검색 (A)

### 저장 구조

| 무엇을 | 어디에 | 설정 |
| --- | --- | --- |
| CT·SEG 원본 `.dcm`과 처리 결과 | 앱 서버 디스크 (JCloud 영구 디스크) | `secrets.toml`의 `[storage] root` 또는 환경 변수 `CASE_STORAGE_ROOT`. 없으면 `data/uploads` |
| 케이스 정보 | Cloud Firestore `cases/{case_id}` 문서 | `secrets.toml`의 `[firebase]` (서비스 계정 키) |

로그인과 Firestore 저장을 사용하려면 [Firebase 설정](#1-준비물과-firebase-설정)을 완료합니다. `.streamlit/secrets.toml`과 Firebase의 기본 파일명으로 내려받은 서비스 계정 JSON은 `.gitignore` 대상입니다.

원본은 업로드 한 번마다 `{root}/cases/{case_id}/{upload_id}/0001.dcm, 0002.dcm, …`에 저장됩니다. 원본 파일명은 겹칠 수 있어 선택 순서대로 번호를 붙입니다.

### 등록 순서

1. `case_validation.py`에서 케이스 ID 형식(영문 대문자·숫자·`_`·`-`)과 중복 여부, 파일 선택 여부, 확장자와 빈 파일을 검사합니다. 등록 화면은 배정할 검토자가 활성 상태인지 확인합니다.
2. 원본 저장: 임시 폴더에 모두 쓴 뒤 최종 폴더로 옮깁니다
3. 시리즈 검사: B의 `dicom_ct.load_ct_series`로 저장 폴더를 읽어 한 CT 시리즈인지 확인합니다. SEG를 첨부하면 참조 시리즈와 단면도 대조합니다. 실패하면 이번 업로드 폴더를 지우고 검사 실패 이유를 보여 줍니다
4. Firestore 문서 생성: `create()`라서 같은 ID가 이미 있으면 실패하고, 기존 문서는 덮어쓰지 않습니다
   - 중복·권한 거절처럼 **확정 실패**면 이번 업로드 폴더를 지웁니다
   - 타임아웃처럼 **결과를 알 수 없으면** 늦게 저장될 수 있어 파일을 보존하고 안내합니다

### Firestore 문서 필드 (`cases/{case_id}`)

| 필드 | 값 |
| --- | --- |
| `case_id`, `exam_type` | 케이스 ID, 검사 종류 (`치료 전 CT` / `치료 후 CT`) |
| `image_ref` | 저장 폴더 기준 상대 경로 (예: `cases/HCC_025/20261125T0100_ab12cd34`). 화면에서 서버 절대 경로로 바꿔 뷰어에 넘깁니다 |
| `series_uid`, `slice_count` | 시리즈 검사에서 읽은 SeriesInstanceUID와 실제 단면 수 |
| `file_count`, `total_bytes`, `storage_backend` | 업로드 파일 수·크기, 저장 방식 (`jcloud_disk`) |
| `review_status`, `assignee_uid` | 검토 상태(처음 `검토 대기`), 배정된 검토자 UID |
| `created_by`, `created_at` | 등록자 UID, 서버 기록 시각 |

### 목록·검색

- 모든 접속자가 Firestore 목록을 30초 동안 함께 캐시해 읽기 횟수를 줄입니다. 다른 사람이 방금 등록한 케이스는 표 오른쪽 위 새로고침 버튼으로 바로 불러옵니다.
- 케이스 ID 부분 일치(대소문자 무시)와 검토 상태로 거릅니다. 계산은 `case_list.py`에 있어 Streamlit 없이 테스트합니다.
- 문서 값이 빠지거나 형식이 잘못돼도 목록이 깨지지 않도록 기본값을 채웁니다.

### 파일 구성

| 파일 | 역할 |
| --- | --- |
| `case_ui.py` | Streamlit 화면 조각. `app.py`는 `load_cases`, `render_storage_notice`, `render_register_form`, `render_case_table`만 부릅니다 |
| `case_validation.py` | 등록 입력 검사 |
| `case_store.py` | 원본 저장(`LocalFileStorage`), Firestore 저장소, 등록 순서(`register_case`) |
| `case_list.py` | 문서 → 목록 레코드 변환, 검색·필터·상태별 개수 |

## LiteMedSAM 로딩 확인

본 프로젝트는 bowang-lab의 사전학습 모델 LiteMedSAM을 추가 학습 없이 사용합니다. 검토자가 간 CT 단면에서 관심 부위를 드래그하면 모델이 해당 영역의 윤곽을 추정하고, 참고 SEG가 있으면 두 결과를 비교합니다.

프로젝트 폴더에 `models` 폴더를 만들고, [공식 LiteMedSAM 가중치](https://raw.githubusercontent.com/bowang-lab/MedSAMSlicer/14c756fdd8ec49af17b083f07deae482c1013f6b/MedSAMLite/Resources/server_essentials/medsam_interface/models/classic/medsam_lite.pth)를 `models/lite_medsam.pth`로 저장합니다. 가중치 파일은 Git에서 제외됩니다.

```bash
uv run --no-project --managed-python --python 3.12 --with-requirements requirements-ai.txt python -B ai_segmentation.py
```

성공하면 `LiteMedSAM 로딩 완료 (cpu, 추론 모드)`가 표시됩니다. 모델 구성은 [공식 LiteMedSAM 추론 코드](https://github.com/bowang-lab/MedSAM/blob/b0fab476e54e631dd412b25e0db9fdf2a2b0f54c/CVPR24_LiteMedSAM_infer.py)를 따릅니다. `third_party/litemedsam/`에는 [원본 TinyViT 인코더](https://github.com/bowang-lab/MedSAM/blob/b0fab476e54e631dd412b25e0db9fdf2a2b0f54c/tiny_vit_sam.py)와 라이선스가 들어 있습니다.

AI 기능을 포함해 웹앱을 실행하려면 다음 명령을 사용합니다.

```bash
uv run --no-project --managed-python --python 3.12 --with-requirements requirements.txt --with-requirements requirements-ai.txt python -B -m streamlit run app.py
```

검토자 계정으로 케이스를 열고 **관심 영역(ROI) 분석 → 분석 열기**를 켭니다. 현재 CT에서 영역을 드래그하거나 좌표 슬라이더로 선택한 뒤 **AI 윤곽 추정**을 누르면, SEG가 없는 단면에서도 모델이 추정한 윤곽을 주황색으로 확인할 수 있습니다.

**AI 추정 단면적**은 모델이 마스크에 포함한 픽셀 수에 DICOM의 행·열 픽셀 간격(mm)을 각각 곱한 뒤 100으로 나눈 값(cm²)입니다. 픽셀 간격이 없는 PNG에서는 픽셀 수로 표시합니다. 드래그한 사각형 전체의 크기는 기존 **ROI 면적**에서 확인합니다.

현재 CT 단면과 정렬된 종양 SEG가 있으면 **기존 SEG와 비교**가 켜집니다. 주황색은 AI 윤곽, 민트색은 참고 SEG 윤곽, 보라색은 두 윤곽선이 겹치는 픽셀입니다. 사각형이 참고 SEG 영역 한 곳에 닿으면 그 영역 전체와 AI 마스크를 비교해 면적 차이(AI − SEG)와 Dice를 표시합니다. Dice는 두 마스크의 겹친 픽셀 수를 두 배 한 뒤 두 마스크의 픽셀 수 합으로 나눈 값입니다.

## 테스트

### 새로 받은 저장소에서 기본 테스트 실행

기본 테스트는 Firebase 계정 없이 실행할 수 있습니다. ROI 통계, DICOM 픽셀 간격을 적용한 ROI 면적, 첨부한 PNG의 측정값 처리는 [tests/test_roi_analysis.py](tests/test_roi_analysis.py)에서 확인할 수 있습니다.

[tests/test_seg_upload.py](tests/test_seg_upload.py)의 DICOM 통합 테스트 두 건은 합성 `HCC_001` 자료를 사용합니다. 새로 받은 저장소에서는 다음 명령으로 자료가 필요한 두 건을 제외하고 실행합니다. PyTorch가 필요한 AI 테스트는 기본 환경에서 건너뜁니다.

```bash
uv run --no-project --managed-python --python 3.12 --with-requirements requirements-dev.txt \
  python -B -m pytest -q \
  --deselect=tests/test_seg_upload.py::test_real_dicom_registration_and_analysis \
  --deselect=tests/test_seg_upload.py::test_real_dicom_wrong_reference_rejected
```

### LiteMedSAM 추론 테스트

[LiteMedSAM 로딩 확인](#litemedsam-로딩-확인)에 따라 모델 가중치를 준비한 뒤 다음 명령을 실행합니다. 공식 가중치로 SEG 없이 마스크를 생성하는 테스트와 ROI 좌표·면적·Dice 계산, 화면 연동을 확인합니다.

```bash
uv run --no-project --managed-python --python 3.12 \
  --with-requirements requirements-dev.txt --with-requirements requirements-ai.txt \
  python -B -m pytest -q tests/test_ai_segmentation.py tests/test_ai_segmentation_ui.py
```

### 합성 DICOM 자료와 AI를 포함한 전체 테스트

테스트에 사용할 합성 `HCC_001` CT 48장과 참조 SEG를 아래 위치에 준비합니다. 자료가 필요하면 [합성 CT·SEG를 추가한 커밋](https://github.com/f31142/Project_A/tree/289fcd43bc6eb7109732f432111d33a879b70a01/assets/synthetic_ct/HCC_001)의 폴더를 임시 테스트 복사본에 넣어 검증할 수 있습니다.

```text
assets/synthetic_ct/HCC_001/
├── ct/       # 합성 CT 48장 (.dcm)
└── seg.dcm   # 같은 시리즈의 참조 SEG
```

위 합성 자료와 LiteMedSAM 가중치가 모두 준비되어 있으면 다음 명령으로 전체 테스트를 실행합니다. 자료 없이 실행하면 두 DICOM 통합 테스트에서 파일을 열 수 없다는 오류가 발생합니다.

```bash
uv run --no-project --managed-python --python 3.12 \
  --with-requirements requirements-dev.txt --with-requirements requirements-ai.txt \
  python -B -m pytest -q
```

## JCloud 자동 배포

JCloud 서버는 1분마다 `git fetch`로 GitHub `main`에 새 커밋이 있는지 확인합니다. 새 커밋을 받아오면 앱을 재시작합니다. GitHub에 SSH 키를 등록할 필요는 없습니다.

서버의 저장소 폴더(`main` 브랜치)에서 한 번만 설치합니다.

```bash
sudo bash deploy/install_auto_deploy.sh
```

설치하면 앱이 systemd 서비스 `project-a`로 등록되어 재부팅 후에도 자동으로 뜹니다. 기존에 직접 띄워 둔 Streamlit은 종료되고, 포트 같은 `--server.*` 옵션은 그대로 이어 씁니다.

| 확인할 것 | 명령 |
| --- | --- |
| 서버 저장소의 커밋 SHA | `git rev-parse HEAD` |
| 앱 상태 | `systemctl status project-a` |
| 자동 배포 기록 | `journalctl -u project-a-deploy -n 30` |
| 다음 확인 시각 | `systemctl list-timers project-a-deploy` |

서버 폴더에 커밋하지 않은 수정이 있거나 `main`이 아닌 브랜치면 배포를 건너뛰고 기록에 이유를 남깁니다. `.streamlit/secrets.toml`은 저장소에 없으므로 새 키가 필요하면 서버에서 직접 추가합니다.

### JCloud에서 LiteMedSAM 켜기

JCloud의 `project-a` 서비스는 `/home/ubuntu/venv-project-a/bin/python`으로 실행됩니다. 서버에서 `systemctl show project-a --property=ExecStart`로 실행 경로를 확인할 수 있습니다.

자동 배포는 `requirements.txt`의 변경을 처리합니다. 머지 후 서버의 저장소 폴더에서 앱 실행 계정으로 아래 명령을 실행해 같은 가상환경에 LiteMedSAM과 CPU용 PyTorch를 설치합니다. `requirements-ai.txt`가 바뀔 때도 이 명령을 다시 실행합니다.

```bash
uv pip install --python /home/ubuntu/venv-project-a/bin/python --torch-backend cpu -r requirements-ai.txt
```

위 **LiteMedSAM 로딩 확인**에 링크한 공식 가중치를 서버 저장소의 `models/lite_medsam.pth`에 저장합니다. 앱과 같은 Python으로 모델 로딩을 확인합니다.

```bash
/home/ubuntu/venv-project-a/bin/python -B ai_segmentation.py
```

가중치를 다른 위치에 저장했다면 로딩 확인 명령 앞에 `LITEMEDSAM_CHECKPOINT=/실제/경로/lite_medsam.pth`를 붙여 실행합니다. 앱도 같은 파일을 열 수 있도록 `sudo systemctl edit project-a`에 다음과 같이 경로를 지정합니다.

```ini
[Service]
Environment="LITEMEDSAM_CHECKPOINT=/srv/project-a/models/lite_medsam.pth"
```

`sudo systemctl restart project-a` 후 배포 주소에서 검토자로 로그인해 **뷰어 열기 → 관심 영역(ROI) 분석 → 분석 열기 → 영역 드래그 → AI 윤곽 추정**을 확인합니다. 모델은 첫 추론 때 메모리에 올라가고 같은 프로세스에서 재사용됩니다. 같은 경로의 가중치를 교체하면 서비스를 재시작합니다. 파일이 없으면 AI 버튼을 눌렀을 때 안내가 표시되며 CT 조회와 ROI 분석은 계속 사용할 수 있습니다.

### 배포 후 시연 확인

1. 서버 저장소에서 `git rev-parse HEAD`로 표시된 SHA를 제출 기준 커밋과 대조합니다.
2. 배포 주소에서 등록자로 로그인해 [시연 케이스](#3-시연-케이스-등록)를 등록하고 검토자를 배정합니다. 이미 등록된 시연 케이스가 있으면 배정 상태를 확인합니다.
3. 검토자로 다시 로그인해 케이스를 열고 검토를 시작합니다. 원본과 처리 결과를 비교하고 ROI를 선택해 AI 윤곽 추정과 기존 SEG 비교를 확인합니다.
4. 처리 결과, 메모, 요약 리포트를 저장한 뒤 검토를 완료합니다. 다시 로그인해 케이스와 저장된 처리 결과·검토 기록을 조회합니다.
