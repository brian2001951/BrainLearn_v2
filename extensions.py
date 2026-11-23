"""여러 모듈이 같이 쓰는 객체 (순환 import 방지용)"""
import threading

from flask_socketio import SocketIO

socketio = SocketIO(cors_allowed_origins=None, async_mode="threading")

# Socket.IO 연결 sid -> user_id (비로그인 None) — 브라우저 클라이언트
CLIENTS = {}
# Socket.IO 연결 sid -> {"uid", "token", "touched"} — 학생 PC 의 EEG 브리지 (eeg/bridge_client.py)
BRIDGES = {}
CLIENTS_LOCK = threading.Lock()


def connected_uids():
    with CLIENTS_LOCK:
        return {u for u in CLIENTS.values() if u}
