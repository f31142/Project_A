from types import SimpleNamespace
from unittest.mock import Mock

from user_display import EmailDirectory, _firebase_email


def test_email_lookup_cached_within_render():
    lookup = Mock(return_value='reviewer@example.com')
    directory = EmailDirectory(lookup)
    assert directory.label('reviewer-uid') == 'reviewer@example.com'
    assert directory.label('reviewer-uid', 'en') == 'reviewer@example.com'
    lookup.assert_called_once_with('reviewer-uid')


def test_recorded_email_is_preserved_without_lookup():
    lookup = Mock(side_effect=RuntimeError)
    directory = EmailDirectory(lookup)
    assert directory.label('old-uid', recorded_email='old@example.com') == 'old@example.com'
    lookup.assert_not_called()


def test_lookup_failure_never_exposes_uid():
    lookup = Mock(side_effect=RuntimeError)
    directory = EmailDirectory(lookup)
    assert directory.label('secret-uid') == '이메일 확인 불가'
    assert directory.label('secret-uid', 'en') == 'Email unavailable'
    assert directory.label(None) == '미지정'
    assert directory.label(None, 'en') == 'Not set'
    lookup.assert_called_once_with('secret-uid')


def test_picker_mapping_keeps_uid_as_value_and_omits_missing_emails():
    emails = {'uid-1': 'z@example.com', 'uid-2': 'a@example.com', 'uid-3': None}
    directory = EmailDirectory(emails.get)
    assert list(directory.reviewer_options(emails).items()) == [
        ('uid-2', 'a@example.com'), ('uid-1', 'z@example.com')]


def test_lookup_uses_existing_named_firebase_app(monkeypatch):
    import sys
    app = object()
    get_app = Mock(return_value=app)
    get_user = Mock(return_value=SimpleNamespace(email='user@example.com'))
    monkeypatch.setitem(sys.modules, 'firebase_admin', SimpleNamespace(get_app=get_app, auth=SimpleNamespace(get_user=get_user)))
    assert _firebase_email('uid') == 'user@example.com'
    get_app.assert_called_once_with('case_store')
    get_user.assert_called_once_with('uid', app=app)
