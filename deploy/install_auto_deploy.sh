#!/usr/bin/env bash
# JCloud 서버에서 한 번만 실행합니다:  sudo bash deploy/install_auto_deploy.sh
#
# 1. Streamlit 앱을 systemd 서비스(project-a)로 등록합니다.
#    서버가 재부팅되거나 앱이 죽어도 자동으로 다시 뜹니다.
# 2. 1분마다 GitHub main을 확인해 새 커밋이 있으면 받아서 앱을 재시작하는
#    타이머(project-a-deploy.timer)를 등록합니다.
set -euo pipefail

SERVICE="project-a"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN_USER="${SUDO_USER:-}"

if [ "$(id -u)" -ne 0 ] || [ -z "$RUN_USER" ] || [ "$RUN_USER" = "root" ]; then
  echo "평소 쓰는 계정으로 접속한 뒤 sudo를 붙여 실행하세요: sudo bash deploy/install_auto_deploy.sh" >&2
  exit 1
fi
RUN_HOME="$(getent passwd "$RUN_USER" | cut -d: -f6)"
as_user() { sudo -u "$RUN_USER" -H bash -lc "$*"; }

echo "저장소: $REPO_DIR"
echo "실행 계정: $RUN_USER"

# 저장소가 main 브랜치인지 확인합니다.
BRANCH="$(as_user "cd '$REPO_DIR' && git rev-parse --abbrev-ref HEAD")"
if [ "$BRANCH" != "main" ]; then
  echo "저장소가 main이 아니라 $BRANCH 브랜치입니다. 'git checkout main' 후 다시 실행하세요." >&2
  exit 1
fi

# 지금 떠 있는 Streamlit을 어떤 Python으로, 어떤 옵션(포트, 주소 등)으로 켰는지 읽어
# 그대로 이어 씁니다. 예: /home/ubuntu/venv-project-a/bin/python -m streamlit run app.py --server.port 8080
OLD_PIDS="$(pgrep -u "$RUN_USER" -f 'streamlit run' || true)"
OLD_PYTHON=""
EXTRA_ARGS=""
for pid in $OLD_PIDS; do
  argv=()
  mapfile -d '' -t argv < "/proc/$pid/cmdline" 2>/dev/null || continue
  for i in "${!argv[@]}"; do
    [ "${argv[$i]}" = "run" ] || continue
    EXTRA_ARGS="${argv[*]:$((i + 2))}"   # 'run app.py' 뒤의 옵션 전부(값 포함)
    case "${argv[0]}" in
      /*/python*) OLD_PYTHON="${argv[0]}" ;;
      /*/streamlit) OLD_PYTHON="$(dirname "${argv[0]}")/python" ;;
    esac
    break 2
  done
done
[ -n "$EXTRA_ARGS" ] && echo "기존 실행 옵션 유지: $EXTRA_ARGS"

# 실행 명령: 지금 앱을 켠 Python > 저장소의 .venv > README의 uv 명령 순서로 씁니다.
APP_PYTHON=""
if [ -n "$OLD_PYTHON" ] && as_user "'$OLD_PYTHON' -c 'import streamlit'" >/dev/null 2>&1; then
  APP_PYTHON="$OLD_PYTHON"
elif [ -x "$REPO_DIR/.venv/bin/python" ]; then
  APP_PYTHON="$REPO_DIR/.venv/bin/python"
fi

if [ -n "$APP_PYTHON" ]; then
  EXEC_START="$APP_PYTHON -B -m streamlit run app.py $EXTRA_ARGS"
else
  UV_BIN="$(as_user 'command -v uv' || true)"
  if [ -z "$UV_BIN" ]; then
    echo ".venv도 uv도 찾지 못했습니다. 앱을 어떻게 실행하는지 확인해 주세요." >&2
    exit 1
  fi
  EXEC_START="$UV_BIN run --no-project --managed-python --python 3.12 --with-requirements requirements.txt python -B -m streamlit run app.py $EXTRA_ARGS"
fi
echo "실행 명령: $EXEC_START"

chmod +x "$REPO_DIR/deploy/auto_deploy.sh"

cat > "/etc/systemd/system/$SERVICE.service" <<EOF
[Unit]
Description=Project_A Streamlit app
After=network-online.target
Wants=network-online.target

[Service]
User=$RUN_USER
WorkingDirectory=$REPO_DIR
Environment=HOME=$RUN_HOME
Environment=PATH=$RUN_HOME/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=$EXEC_START
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

cat > "/etc/systemd/system/$SERVICE-deploy.service" <<EOF
[Unit]
Description=Project_A: pull GitHub main and restart the app when it changes
After=network-online.target

[Service]
Type=oneshot
User=$RUN_USER
WorkingDirectory=$REPO_DIR
Environment=HOME=$RUN_HOME
Environment=APP_PYTHON=$APP_PYTHON
ExecStart=$REPO_DIR/deploy/auto_deploy.sh
EOF

cat > "/etc/systemd/system/$SERVICE-deploy.timer" <<EOF
[Unit]
Description=Project_A: check GitHub main every minute

[Timer]
OnBootSec=1min
OnUnitActiveSec=1min

[Install]
WantedBy=timers.target
EOF

# 배포 스크립트가 비밀번호 없이 앱 재시작만 할 수 있게 허용합니다.
SUDOERS="/etc/sudoers.d/$SERVICE-deploy"
echo "$RUN_USER ALL=(root) NOPASSWD: /usr/bin/systemctl restart $SERVICE" > "$SUDOERS.tmp"
chmod 440 "$SUDOERS.tmp"
visudo -cf "$SUDOERS.tmp" >/dev/null
mv "$SUDOERS.tmp" "$SUDOERS"

# 직접 띄워 둔 기존 Streamlit을 끄고 서비스로 다시 띄웁니다.
if [ -n "$OLD_PIDS" ]; then
  echo "기존 Streamlit 프로세스 종료: $OLD_PIDS"
  pkill -u "$RUN_USER" -f 'streamlit run' || true
  sleep 2
fi

systemctl daemon-reload
systemctl enable --now "$SERVICE.service"
systemctl enable --now "$SERVICE-deploy.timer"

echo
echo "설치 완료. 확인 명령:"
echo "  systemctl status $SERVICE              # 앱 상태"
echo "  journalctl -u $SERVICE-deploy -n 30    # 자동 배포 기록"
echo "  systemctl list-timers $SERVICE-deploy  # 다음 확인 시각"
