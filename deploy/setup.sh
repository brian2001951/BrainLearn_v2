#!/usr/bin/env bash
# BrainLearn — EC2(Ubuntu 24.04) 한 대에 전부 설치: MySQL + 앱(systemd) + Caddy(HTTPS 자동 발급)
#
#   sudo bash deploy/setup.sh www.example.com
#
# 다시 실행해도 안전하다(코드 갱신·패키지 갱신·서비스 재시작만 다시 한다). DB 비밀번호·SECRET_KEY 는 처음 한 번만 만든다.
# 전제: 이 저장소를 clone 한 폴더(예: ~/brainlearn)에서 실행하고, 도메인의 A 레코드가 이 서버의 고정 IP(Elastic IP)를 가리킨다.
# 자세한 순서는 deploy/DEPLOY.md
set -euo pipefail

WWW="${1:-}"
if [[ -z "$WWW" || "$WWW" != www.* ]]; then
  echo "사용법: sudo bash deploy/setup.sh www.도메인.com"; exit 1
fi
APEX="${WWW#www.}"
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_USER="${SUDO_USER:-ubuntu}"   # 저장소를 clone 한 계정으로 실행 (git pull 권한 문제 방지)
[[ $EUID -eq 0 ]] || { echo "sudo 로 실행하세요"; exit 1; }

say() { printf '\n\033[1;34m[BrainLearn]\033[0m %s\n' "$*"; }

say "1/7 시스템 패키지 (python, mysql, caddy)"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3-venv python3-pip mysql-server debian-keyring debian-archive-keyring apt-transport-https curl gnupg >/dev/null
if ! command -v caddy >/dev/null; then
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' > /etc/apt/sources.list.d/caddy-stable.list
  apt-get update -qq && apt-get install -y -qq caddy >/dev/null
fi

say "2/7 메모리 여유 (2GB 스왑 — lightgbm 설치·학습 중 메모리 부족 방지)"
if ! swapon --show | grep -q /swapfile; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

say "3/7 폴더 (실행 계정: ${APP_USER})"
mkdir -p "$APP_DIR/models"

say "4/7 MySQL (DB·계정·스키마·학습자료 시드)"
systemctl enable --now mysql >/dev/null
ENV="$APP_DIR/.env"
if [[ -f "$ENV" ]] && grep -q '^DB_URL=' "$ENV"; then
  DB_PW="$(sed -n 's#^DB_URL=mysql+pymysql://brainlearn:\([^@]*\)@.*#\1#p' "$ENV")"
else
  DB_PW="$(openssl rand -hex 16)"
fi
mysql -uroot <<SQL
CREATE DATABASE IF NOT EXISTS brainlearn DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER IF NOT EXISTS 'brainlearn'@'localhost' IDENTIFIED BY '${DB_PW}';
ALTER USER 'brainlearn'@'localhost' IDENTIFIED BY '${DB_PW}';
GRANT ALL PRIVILEGES ON brainlearn.* TO 'brainlearn'@'localhost';
FLUSH PRIVILEGES;
SQL
TABLES=$(mysql -uroot -N -e "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='brainlearn'")
if [[ "$TABLES" -eq 0 ]]; then
  mysql -uroot < "$APP_DIR/backend_handoff/schema.sql"
  mysql -uroot < "$APP_DIR/backend_handoff/seed_materials.sql"
  echo "  스키마·학습자료 시드 적용 완료"
else
  echo "  기존 테이블 ${TABLES}개 유지 (스키마 재적용 안 함)"
fi

say "5/7 .env (운영 설정)"
if [[ ! -f "$ENV" ]]; then
  cat > "$ENV" <<EOF
DB_URL=mysql+pymysql://brainlearn:${DB_PW}@localhost:3306/brainlearn?charset=utf8mb4
SECRET_KEY=$(openssl rand -hex 32)
EEG_SOURCE=none
PORT=5000
ML_MIN_ACCURACY=50
SESSION_MAX_HOURS=6
LOGIN_MAX_FAILS=8
LOGIN_WINDOW_SEC=300
COOKIE_SECURE=1
TRUST_PROXY=1
EOF
  echo "  새 .env 생성 (DB 비밀번호·SECRET_KEY 무작위 생성)"
else
  echo "  기존 .env 유지"
fi
chmod 600 "$ENV"

say "6/7 파이썬 패키지 + 서비스"
python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install -q --upgrade pip
"$APP_DIR/.venv/bin/pip" install -q -r "$APP_DIR/requirements-backend.txt" simple-websocket
chown -R "$APP_USER:$APP_USER" "$APP_DIR"
cat > /etc/systemd/system/brainlearn.service <<EOF
[Unit]
Description=BrainLearn backend
After=network.target mysql.service
Requires=mysql.service

[Service]
User=${APP_USER}
WorkingDirectory=${APP_DIR}
Environment=PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8
ExecStart=${APP_DIR}/.venv/bin/python app.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable brainlearn >/dev/null
systemctl restart brainlearn

say "7/7 Caddy (HTTPS 인증서 자동 발급 · ${APEX} → ${WWW} 리다이렉트 · 웹소켓 프록시)"
cat > /etc/caddy/Caddyfile <<EOF
${WWW} {
	encode gzip
	reverse_proxy 127.0.0.1:5000
}

${APEX} {
	redir https://${WWW}{uri} permanent
}
EOF
systemctl enable caddy >/dev/null
systemctl reload caddy || systemctl restart caddy

sleep 4
if systemctl is-active --quiet brainlearn && curl -fs -o /dev/null http://127.0.0.1:5000/; then
  say "완료 — https://${WWW}  (인증서 발급에 1~2분 걸릴 수 있음)"
else
  say "앱이 아직 안 떴어요. 로그 확인:  sudo journalctl -u brainlearn -n 50 --no-pager"
fi
echo "  앱 로그:    sudo journalctl -u brainlearn -f"
echo "  HTTPS 로그: sudo journalctl -u caddy -n 50 --no-pager"
echo "  코드 갱신:  cd ${APP_DIR} && git pull && sudo bash deploy/setup.sh ${WWW}"
