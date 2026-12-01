"""D 담당: Firebase 이메일/비밀번호 인증과 Firestore 역할 확인."""
import requests

from permissions import ROLE_PERMISSIONS, User


class AuthError(Exception):
    """화면에 표시해도 안전한 인증 오류."""


class AuthService:
    def __init__(self, api_key, verify_token, db):
        self.api_key = api_key
        self.verify_token = verify_token
        self.db = db

    def sign_in(self, email, password):
        if not email.strip() or not password:
            raise AuthError("이메일과 비밀번호를 입력해 주세요.")
        try:
            response = requests.post(
                "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword",
                params={"key": self.api_key},
                json={"email": email.strip(), "password": password, "returnSecureToken": True},
                timeout=15,
            )
            if response.status_code == 429:
                raise AuthError("로그인 요청이 너무 많습니다. 잠시 후 다시 시도해 주세요.")
            if not response.ok:
                raise AuthError("로그인하지 못했습니다. 계정 정보와 Firebase 설정을 확인해 주세요.")
            token = response.json().get("idToken")
        except (requests.RequestException, ValueError):
            raise AuthError("Firebase 인증 서버에 연결하지 못했습니다.") from None
        if not isinstance(token, str) or not token:
            raise AuthError("유효한 인증 토큰을 받지 못했습니다.")
        self.resolve_user(token)
        return token

    def resolve_user(self, token):
        if not isinstance(token, str) or not token:
            raise AuthError("로그인이 필요합니다.")
        try:
            claims = self.verify_token(token)
            uid = claims.get("uid")
            if not isinstance(uid, str) or not uid or "/" in uid:
                raise AuthError("사용자 식별 정보가 올바르지 않습니다.")
        except AuthError:
            raise
        except Exception:
            raise AuthError("인증이 만료되었거나 유효하지 않습니다. 다시 로그인해 주세요.") from None
        try:
            snapshot = self.db.collection("users").document(uid).get(timeout=10)
            data = snapshot.to_dict() if snapshot.exists else None
        except Exception:
            raise AuthError("사용자 권한 정보를 조회하지 못했습니다.") from None
        if not isinstance(data, dict) or data.get("active") is not True:
            raise AuthError("등록되지 않았거나 비활성화된 사용자입니다.")
        role = data.get("role")
        if not isinstance(role, str) or role not in ROLE_PERMISSIONS:
            raise AuthError("사용자 역할이 올바르지 않습니다.")
        return User(uid, claims.get("email") or "", role)


def build_auth_service(service_account, api_key):
    """A 파트의 named Firebase 앱(case_store)을 그대로 사용합니다."""
    import firebase_admin
    from firebase_admin import auth, firestore
    from case_store import make_firestore_repository

    if not service_account or not isinstance(api_key, str) or not api_key.strip():
        raise AuthError("Firebase 연결 및 [firebase_auth] api_key 설정을 확인해 주세요.")
    try:
        make_firestore_repository(service_account)
        app = firebase_admin.get_app("case_store")
        db = firestore.client(app)
    except Exception:
        raise AuthError("Firebase 서비스 계정 설정을 확인해 주세요.") from None
    return AuthService(
        api_key.strip(),
        lambda token: auth.verify_id_token(token, app=app, check_revoked=True),
        db,
    )
