"""D 담당: Firebase UID는 유지하고 화면에 표시할 이메일만 조회한다."""


def _email(value):
    return value.strip() if isinstance(value, str) and value.strip() else None


def _firebase_email(uid):
    import firebase_admin
    from firebase_admin import auth

    return auth.get_user(uid, app=firebase_admin.get_app('case_store')).email


class EmailDirectory:
    """화면 렌더링 단위로 중복 조회를 줄인다. 권한 판단에는 사용하지 않는다."""

    def __init__(self, lookup=None):
        self.lookup = lookup if lookup is not None else _firebase_email
        self.cache = {}

    def email(self, uid):
        if not isinstance(uid, str) or not uid.strip():
            return None
        if uid not in self.cache:
            try:
                self.cache[uid] = _email(self.lookup(uid))
            except Exception:
                # 삭제된 계정, 인증 권한 부족, 일시적 네트워크 장애 등.
                self.cache[uid] = None
        return self.cache[uid]

    def label(self, uid, lang='ko', *, recorded_email=None):
        saved = _email(recorded_email)
        if saved:
            return saved
        if not uid:
            return '미지정' if lang == 'ko' else 'Not set'
        return self.email(uid) or ('이메일 확인 불가' if lang == 'ko' else 'Email unavailable')

    def reviewer_options(self, uids):
        """UID -> 이메일. 이메일 확인이 안 되는 계정은 선택 대상에서 제외한다."""
        labels = {}
        for uid in uids:
            email = self.email(uid)
            if email:
                labels[uid] = email
        return dict(sorted(labels.items(), key=lambda pair: (pair[1].casefold(), pair[0])))
