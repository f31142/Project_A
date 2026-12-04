"""D 담당: 역할별 권한 정책. UI와 서버 작업에서 함께 사용합니다."""
from dataclasses import dataclass

REGISTRAR = "registrar"
REVIEWER = "reviewer"
VIEW = "view"
REGISTER = "register"
REVIEW = "review"

ROLE_PERMISSIONS = {
    REGISTRAR: frozenset({VIEW, REGISTER}),
    REVIEWER: frozenset({VIEW, REVIEW}),
}


@dataclass(frozen=True)
class User:
    uid: str
    email: str
    role: str


def can(user, permission):
    return isinstance(user, User) and permission in ROLE_PERMISSIONS.get(user.role, ())
