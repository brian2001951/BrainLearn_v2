"""환경변수 설정. 비밀번호·키는 코드에 쓰지 않고 .env 또는 환경변수로만 받는다."""
import os
import secrets
from datetime import datetime, timezone

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _load_dotenv(path):
    """python-dotenv 없이도 동작하는 최소 .env 로더 (이미 설정된 환경변수는 덮어쓰지 않음)"""
    if not os.path.exists(path):
        return False
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            os.environ.setdefault(k, v)
    return True


ENV_FILE = os.path.join(BASE_DIR, ".env")
ENV_LOADED = _load_dotenv(ENV_FILE)

DB_URL = os.environ.get("DB_URL", "")
SECRET_KEY = os.environ.get("SECRET_KEY") or ""
SECRET_KEY_GENERATED = not SECRET_KEY
if not SECRET_KEY:
    SECRET_KEY = secrets.token_hex(32)   # 재시작하면 로그인이 풀린다 → .env에 넣으라고 안내

# EEG 입력: tgc(실제 헤드셋, ThinkGear Connector) | simulator(헤드셋 없이 시연·개발)
#          | none(서버에 헤드셋 없음 — 클라우드 배포. 학생 PC의 eeg/bridge_client.py 가 뇌파를 보낸다)
EEG_SOURCE = os.environ.get("EEG_SOURCE", "tgc").strip().lower()
if EEG_SOURCE not in ("tgc", "simulator", "none"):
    EEG_SOURCE = "tgc"
TGC_HOST = os.environ.get("TGC_HOST", "127.0.0.1")
TGC_PORT = int(os.environ.get("TGC_PORT", "13854"))

PORT = int(os.environ.get("PORT", "5000"))

# 개인화 모델의 교차검증 정확도가 이 값(%) 이상일 때만 실시간 상태에 모델 예측을 쓴다 (미만이면 기본 규칙 분류)
ML_MIN_ACCURACY = float(os.environ.get("ML_MIN_ACCURACY", "50"))

# 로그인 시도 제한: LOGIN_WINDOW_SEC 안에 LOGIN_MAX_FAILS 번 실패하면 잠시 429
LOGIN_MAX_FAILS = int(os.environ.get("LOGIN_MAX_FAILS", "8"))
LOGIN_WINDOW_SEC = int(os.environ.get("LOGIN_WINDOW_SEC", "300"))

# 진행 중인 세션이 이 시간(시간 단위)을 넘기면 자동 종료한다 (브라우저를 닫고 잊은 세션이 통계를 망치지 않게). 0 = 끄기
SESSION_MAX_HOURS = float(os.environ.get("SESSION_MAX_HOURS", "6"))

# HTTPS 뒤에서 운영할 때 1 — 세션 쿠키에 Secure 플래그를 붙인다 (로컬 http 시연에서는 0)
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "0").strip().lower() in ("1", "true", "yes")
# 리버스 프록시(nginx·ALB) 뒤에서 실행하면 앞단 프록시 개수(보통 1). 0 = 프록시 없음(로컬). X-Forwarded-For 를 믿는 깊이
TRUST_PROXY = int(os.environ.get("TRUST_PROXY", "0") or 0)
VERSION = "2.1.0"

MODEL_DIR = os.path.join(BASE_DIR, "models")
MATERIAL_ROOT = os.path.join(BASE_DIR, "static", "materials")

# 서버 로컬 시간대 오프셋(초). 시간대별 집계를 SQL에서 할 때 쓴다 (KST = 32400)
UTC_OFFSET = int(datetime.now(timezone.utc).astimezone().utcoffset().total_seconds())
