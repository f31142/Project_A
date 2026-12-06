#!/usr/bin/env bash
# JCloud 서버에서 1분마다 실행됩니다 (project-a-deploy.timer).
# GitHub main에 새 커밋이 있으면 받아 오고 Streamlit 앱을 재시작합니다.
# 새 커밋이 없으면 git fetch 한 번만 하고 바로 끝납니다.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BRANCH="${DEPLOY_BRANCH:-main}"
SERVICE="${DEPLOY_SERVICE:-project-a}"

cd "$REPO_DIR"

# 이전 배포가 아직 끝나지 않았으면 이번 차례는 건너뜁니다.
exec 9>"/tmp/${SERVICE}-deploy.lock"
flock -n 9 || exit 0

git fetch --quiet origin "$BRANCH"
OLD="$(git rev-parse HEAD)"
NEW="$(git rev-parse "origin/$BRANCH")"
[ "$OLD" = "$NEW" ] && exit 0

CURRENT="$(git rev-parse --abbrev-ref HEAD)"
if [ "$CURRENT" != "$BRANCH" ]; then
  echo "서버 폴더가 $BRANCH가 아니라 $CURRENT 브랜치라서 배포하지 않습니다." >&2
  exit 1
fi
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "서버 폴더에 커밋하지 않은 수정이 있어 배포하지 않습니다:" >&2
  git status --short --untracked-files=no >&2
  exit 1
fi
if ! git merge --ff-only --quiet "origin/$BRANCH"; then
  echo "서버의 $BRANCH가 GitHub와 갈라져 있어 배포하지 않습니다." >&2
  exit 1
fi

echo "배포: ${OLD:0:7} -> ${NEW:0:7}"
git log --oneline "$OLD..$NEW"

# venv로 실행 중이면(APP_PYTHON, 설치 스크립트가 넣어 줌) requirements.txt가 바뀌었을 때
# 라이브러리를 설치합니다. uv run --with-requirements로 실행 중이면 재시작할 때 uv가 알아서 설치합니다.
APP_PYTHON="${APP_PYTHON:-}"
if git diff --name-only "$OLD" "$NEW" | grep -qx 'requirements.txt' && [ -n "$APP_PYTHON" ]; then
  echo "requirements.txt가 바뀌어 라이브러리를 설치합니다."
  "$APP_PYTHON" -m pip install --quiet --no-cache-dir -r requirements.txt
fi

sudo -n /usr/bin/systemctl restart "$SERVICE"
echo "$SERVICE 재시작 완료"
