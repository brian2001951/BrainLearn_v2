"""EEG 브리지용 개인 기기 토큰 (API_CONTRACT §12).

서버를 클라우드에 올리면 학생 PC 의 ThinkGear Connector 에 직접 닿을 수 없으므로,
학생 PC 에서 eeg/bridge_client.py 가 이 토큰으로 서버에 접속해 뇌파 패킷을 밀어 넣는다.

- 토큰 원문은 발급 응답에 한 번만 나가고, DB 에는 sha256 해시만 저장한다 (device_tokens.token_hash)
- 사용자당 토큰 1개. 다시 발급하면 이전 토큰은 즉시 무효
"""
import hashlib
import secrets

from flask import Blueprint, jsonify

import db
from auth import current_uid, login_required
from eeg import pipeline as eeg_pipeline
from extensions import BRIDGES, CLIENTS_LOCK, socketio
from services import iso, now

bp = Blueprint("device", __name__)


def token_hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def user_for_token(token):
    """토큰 → user_id (없거나 틀리면 None)"""
    if not token or not isinstance(token, str) or len(token) > 200:
        return None
    r = db.row("SELECT t.user_id FROM device_tokens t JOIN users u ON u.user_id = t.user_id WHERE t.token_hash = :h",
               h=token_hash(token.strip()))
    return r["user_id"] if r else None


def touch(token_or_uid, by_uid=False):
    try:
        if by_uid:
            db.execute("UPDATE device_tokens SET last_seen = :t WHERE user_id = :uid", t=now(), uid=token_or_uid)
        else:
            db.execute("UPDATE device_tokens SET last_seen = :t WHERE token_hash = :h", t=now(), h=token_hash(token_or_uid))
    except Exception as e:  # pragma: no cover
        print(f"[브리지] last_seen 갱신 실패: {e}")


def status(uid):
    r = db.row("SELECT created_at, last_seen FROM device_tokens WHERE user_id = :uid", uid=uid)
    p = eeg_pipeline.get()
    return {"issued": bool(r), "created_at": iso(r["created_at"]) if r else None,
            "last_seen": iso(r["last_seen"]) if r and r["last_seen"] else None,
            "connected": bool(p and p.bridge_connected(uid))}


@bp.get("/api/device/token")
@login_required
def api_device_status():
    return jsonify(status(current_uid()))


@bp.post("/api/device/token")
@login_required
def api_device_issue():
    uid = current_uid()
    token = "bl_" + secrets.token_urlsafe(32)
    with db.tx() as c:
        db.execute("DELETE FROM device_tokens WHERE user_id = :uid", conn=c, uid=uid)
        db.execute("INSERT INTO device_tokens (user_id, token_hash, created_at) VALUES (:uid, :h, :t)", conn=c,
                   uid=uid, h=token_hash(token), t=now())
    kick_bridges(uid)   # 이전 토큰으로 붙어 있던 브리지는 끊는다 (새 토큰으로 다시 실행해야 함)
    return jsonify({"ok": True, "token": token, **status(uid)}), 201


def kick_bridges(uid):
    """이 사용자의 브리지 소켓을 모두 끊는다 (disconnect 핸들러가 BRIDGES 정리 · pipeline.bridge_disconnect 호출)"""
    with CLIENTS_LOCK:
        sids = [sid for sid, b in BRIDGES.items() if b["uid"] == uid]
    for sid in sids:
        try:
            socketio.server.disconnect(sid, namespace="/")
        except Exception as e:  # pragma: no cover
            print(f"[브리지] 소켓 종료 실패 ({sid}): {e}")
    return len(sids)


@bp.delete("/api/device/token")
@login_required
def api_device_revoke():
    uid = current_uid()
    db.execute("DELETE FROM device_tokens WHERE user_id = :uid", uid=uid)
    kick_bridges(uid)
    p = eeg_pipeline.get()
    if p:
        p.bridge_forget(uid)
    return jsonify({"ok": True})
