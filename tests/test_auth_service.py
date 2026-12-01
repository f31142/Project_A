from unittest.mock import Mock, patch

import pytest
import requests

from auth_service import AuthError, AuthService
from permissions import REGISTER, REVIEW, VIEW, User, can


def backend(data=None, *, exists=True):
    db = Mock()
    snapshot = db.collection.return_value.document.return_value.get.return_value
    snapshot.exists = exists
    snapshot.to_dict.return_value = data
    verify = Mock(return_value={"uid": "test-uid", "email": "test@example.com"})
    return AuthService("test-key", verify, db), snapshot


@pytest.mark.parametrize("role,register,review", [("registrar", True, False), ("reviewer", False, True)])
def test_roles(role, register, review):
    service, _ = backend({"active": True, "role": role})
    user = service.resolve_user("token")
    assert user == User("test-uid", "test@example.com", role)
    assert can(user, VIEW)
    assert can(user, REGISTER) is register
    assert can(user, REVIEW) is review
    assert not can(user, "unknown")
    service.db.collection.assert_called_once_with("users")
    service.db.collection.return_value.document.assert_called_once_with("test-uid")


@pytest.mark.parametrize("data,exists", [
    (None, False), ({"active": False, "role": "reviewer"}, True),
    ({"active": 1, "role": "reviewer"}, True), ({"role": "reviewer"}, True),
    ({"active": True, "role": "admin"}, True), ({"active": True, "role": []}, True),
])
def test_reject_unapproved_user(data, exists):
    service, _ = backend(data, exists=exists)
    with pytest.raises(AuthError):
        service.resolve_user("token")


def test_bad_token_never_reads_firestore():
    service, _ = backend({"active": True, "role": "reviewer"})
    service.verify_token.side_effect = ValueError("invalid token")
    with pytest.raises(AuthError):
        service.resolve_user("expired")
    service.db.collection.assert_not_called()


def test_roles_reloaded_on_each_check():
    service, snapshot = backend({"active": True, "role": "reviewer"})
    assert can(service.resolve_user("token"), REVIEW)
    snapshot.to_dict.return_value = {"active": False, "role": "reviewer"}
    with pytest.raises(AuthError):
        service.resolve_user("token")


def test_firestore_failure_denies_access():
    service, _ = backend()
    service.db.collection.side_effect = RuntimeError("private details")
    with pytest.raises(AuthError, match="사용자 권한 정보를 조회하지 못했습니다"):
        service.resolve_user("token")


@patch("auth_service.requests.post")
def test_login_validates_returned_token(post):
    service, _ = backend({"active": True, "role": "registrar"})
    post.return_value.ok = True
    post.return_value.status_code = 200
    post.return_value.json.return_value = {"idToken": "token", "refreshToken": "not-used"}
    assert service.sign_in(" test@example.com ", "example-password") == "token"
    service.verify_token.assert_called_once_with("token")
    assert post.call_args.kwargs["json"]["email"] == "test@example.com"


@patch("auth_service.requests.post")
def test_reject_bad_password(post):
    service, _ = backend()
    post.return_value.ok = False
    post.return_value.status_code = 400
    with pytest.raises(AuthError):
        service.sign_in("test@example.com", "wrong")
    service.verify_token.assert_not_called()


@patch("auth_service.requests.post", side_effect=requests.Timeout)
def test_network_failure(post):
    service, _ = backend()
    with pytest.raises(AuthError):
        service.sign_in("test@example.com", "example-password")


def test_no_permission_without_user():
    assert not can(None, VIEW)
