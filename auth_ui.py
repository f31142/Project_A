"""D 담당: 로그인 화면, 세션 및 로그아웃."""
import streamlit as st

from auth_service import AuthError, build_auth_service
from permissions import can, REGISTRAR

TOKEN_KEY = "d_id_token"
ROLE_KEY = "d_last_role"


@st.cache_resource(show_spinner=False)
def _service():
    try:
        firebase = dict(st.secrets["firebase"])
        api_key = st.secrets["firebase_auth"]["api_key"]
    except (KeyError, FileNotFoundError, st.errors.StreamlitSecretNotFoundError):
        raise AuthError(".streamlit/secrets.toml의 [firebase] 및 [firebase_auth] 설정이 필요합니다.") from None
    return build_auth_service(firebase, api_key)


def _clear_session():
    # 이전 사용자의 케이스, ROI, 메모, 업로드 등의 세션 정보까지 제거합니다.
    st.session_state.clear()


def _resolve():
    token = st.session_state.get(TOKEN_KEY)
    if not token:
        raise AuthError("로그인이 필요합니다.")
    user = _service().resolve_user(token)
    old_role = st.session_state.get(ROLE_KEY)
    if old_role != user.role:
        raise AuthError("사용자 권한이 변경되었습니다. 다시 로그인해 주세요.")
    return user


def _render_login(message=None):
    _, center, _ = st.columns([1, 1.4, 1])
    with center:
        st.title("간암 CT 검토실")
        st.caption("PACS · 사용자 로그인")
        if message:
            st.warning(message)
        with st.form("d_login", clear_on_submit=True):
            email = st.text_input("이메일")
            password = st.text_input("비밀번호", type="password")
            submitted = st.form_submit_button("로그인", type="primary", width="stretch")
        if submitted:
            try:
                service = _service()
                token = service.sign_in(email, password)
                user = service.resolve_user(token)
            except AuthError as error:
                st.error(str(error))
            else:
                _clear_session()
                st.session_state[TOKEN_KEY] = token
                st.session_state[ROLE_KEY] = user.role
                st.rerun()
        st.caption("교육용 비식별 영상 검토 시스템")


def require_login():
    """보호된 데이터 조회 전 실행. 실패 시 앱의 나머지 실행을 중단합니다."""
    message = None
    if st.session_state.get(TOKEN_KEY):
        try:
            return _resolve()
        except AuthError as error:
            _clear_session()
            message = str(error)
    _render_login(message)
    st.stop()


def require_permission(permission):
    """실제 서버 작업 직전에 토큰/역할을 다시 확인합니다. 실패 시 None."""
    try:
        user = _resolve()
    except AuthError as error:
        _clear_session()
        st.error(str(error))
        st.stop()
    if not can(user, permission):
        st.error("이 작업에 대한 권한이 없습니다.")
        return None
    return user


def render_account(user, lang="ko"):
    role_label = ("등록자" if user.role == REGISTRAR else "검토자") if lang == "ko" else user.role.title()
    with st.container(horizontal=True, horizontal_alignment="right", vertical_alignment="center"):
        st.caption(f"{user.email} · {role_label}")
        st.button("로그아웃" if lang == "ko" else "Log out", key="d_logout", on_click=_clear_session)
