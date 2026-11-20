"""학습 세션: /api/session*, /api/sessions  (계약서 §5)"""
from datetime import timedelta

from flask import Blueprint, abort, jsonify, request

import db
from auth import current_uid, login_required
from eeg import pipeline as eeg_pipeline
from extensions import socketio
from ml import train as ml_train
from services import (SESSION_COLS, active_session, downsample, eeg_summary, err, forget_summary, get_session, iso,
                      make_score, materials_map, now, session_item, session_items, session_samples)

bp = Blueprint("sessions", __name__)


def _body():
    return request.get_json(silent=True) or {}


def own_session_or_404(sid):
    s = get_session(sid)
    if not s or s["user_id"] != current_uid():
        abort(404)
    return s


def parse_score(body, required=False):
    c, t = body.get("correct_count"), body.get("total_count")
    if c in ("", None) and t in ("", None):
        if required:
            return None, err(400, "invalid_score", "맞은 개수와 전체 문항 수를 입력하세요")
        return (None, None), None
    try:
        if any(v in ("", None) or isinstance(v, bool) or (isinstance(v, float) and not v.is_integer()) for v in (c, t)):
            raise ValueError
        if any(isinstance(v, str) and not v.strip().lstrip("-").isdigit() for v in (c, t)):
            raise ValueError
        c, t = int(c), int(t)
    except (TypeError, ValueError):
        return None, err(400, "invalid_score", "맞은 개수와 전체 문항 수는 정수여야 합니다")
    if not (1 <= t <= 500):
        return None, err(400, "invalid_score", "전체 문항 수는 1~500 사이여야 합니다")
    if not (0 <= c <= t):
        return None, err(400, "invalid_score", "맞은 개수는 0 이상, 전체 문항 수 이하여야 합니다")
    return (c, t), None


def notify_pipeline():
    p = eeg_pipeline.get()
    if p:
        p.invalidate_actives()


def emit_model_updated(uid, res):
    socketio.emit("model_updated", {"user_id": uid, "cv_accuracy": res["cv_accuracy"], "trained_at": res["trained_at"]},
                  to=f"user:{uid}")


@bp.post("/api/session/start")
@login_required
def api_session_start():
    uid, b = current_uid(), _body()
    mid = b.get("material_id")
    if mid is not None:
        if isinstance(mid, bool) or not isinstance(mid, int) or mid not in materials_map(force=mid not in materials_map()):
            return err(400, "invalid", "존재하지 않는 자료입니다")
    started = now()
    with db.tx() as c:
        # 사용자 행을 잠가서 동시에 두 번 눌러도 세션이 1개만 생기게 한다
        db.execute("SELECT user_id FROM users WHERE user_id = :uid FOR UPDATE", conn=c, uid=uid)
        act = active_session(uid, conn=c)
        if act:
            return err(409, "already_active", "진행 중인 세션이 있습니다", session_id=act["session_id"])
        _, sid = db.execute("INSERT INTO sessions (user_id, material_id, started_at, notes) VALUES (:uid, :mid, :t, '')",
                            conn=c, uid=uid, mid=mid, t=started)
    notify_pipeline()
    return jsonify({"session_id": sid, "started_at": iso(started)})


@bp.get("/api/session/active")
@login_required
def api_session_active():
    act = active_session(current_uid())
    if not act:
        return jsonify({"active": False})
    return jsonify({"active": True, "session_id": act["session_id"], "material_id": act["material_id"],
                    "started_at": iso(act["started_at"]),
                    "elapsed_seconds": max(0, int((now() - act["started_at"]).total_seconds()))})


@bp.post("/api/session/end")
@login_required
def api_session_end():
    uid, b = current_uid(), _body()
    rating = b.get("self_rating")
    if rating not in ("good", "soso", "bad"):
        return err(400, "invalid_rating", "자가평가를 선택하세요")
    sc, e = parse_score(b)
    if e:
        return e
    notes = str(b.get("notes") or "")[:500]
    with db.tx() as c:
        db.execute("SELECT user_id FROM users WHERE user_id = :uid FOR UPDATE", conn=c, uid=uid)
        act = active_session(uid, conn=c)
        if not act:
            return err(400, "no_active_session", "진행 중인 세션이 없습니다")
        db.execute("UPDATE sessions SET ended_at = :t, self_rating = :r, notes = :n, correct_count = :cc, "
                   "total_count = :tc WHERE session_id = :sid", conn=c, t=now(), r=rating, n=notes, cc=sc[0], tc=sc[1],
                   sid=act["session_id"])
    sid = act["session_id"]
    notify_pipeline()
    forget_summary(sid)
    sess = get_session(sid)
    summ = eeg_summary(sess)
    queued = False
    if ml_train.progress(uid)["ready"]:
        queued = ml_train.train_async(uid, on_done=emit_model_updated) or ml_train.is_training(uid)
    return jsonify({"ok": True, "session_id": sid, "score": make_score(*sc),
                    "labeled_samples": summ["valid_samples"], "model": {"retrain_queued": bool(queued)}})


@bp.post("/api/session/cancel")
@login_required
def api_session_cancel():
    uid = current_uid()
    with db.tx() as c:
        db.execute("SELECT user_id FROM users WHERE user_id = :uid FOR UPDATE", conn=c, uid=uid)
        act = active_session(uid, conn=c)
        if not act:
            return err(400, "no_active_session", "진행 중인 세션이 없습니다")
        db.execute("DELETE FROM eeg_samples WHERE session_id = :sid", conn=c, sid=act["session_id"])
        db.execute("DELETE FROM sessions WHERE session_id = :sid", conn=c, sid=act["session_id"])
    notify_pipeline()
    forget_summary(act["session_id"])
    return jsonify({"ok": True})


@bp.get("/api/sessions")
@login_required
def api_sessions():
    a = request.args
    limit = max(1, min(100, a.get("limit", 20, type=int)))
    offset = max(0, a.get("offset", 0, type=int))
    where, params = ["s.user_id = :uid", "s.ended_at IS NOT NULL"], {"uid": current_uid()}
    days = a.get("days", type=int)
    if days:
        where.append("s.started_at >= :cut")
        params["cut"] = now() - timedelta(days=days)
    if a.get("category"):
        if a.get("category") == "자유 학습":
            where.append("(m.material_id IS NULL)")
        else:
            where.append("m.category = :cat")
            params["cat"] = a.get("category")
    if a.get("material_id", type=int):
        where.append("s.material_id = :mid")
        params["mid"] = a.get("material_id", type=int)
    if a.get("rating") in ("good", "soso", "bad"):
        where.append("s.self_rating = :rating")
        params["rating"] = a.get("rating")
    if a.get("scored") in ("1", "0"):
        where.append("s.total_count IS NOT NULL" if a.get("scored") == "1" else "s.total_count IS NULL")
    w = " AND ".join(where)
    cols = ", ".join(f"s.{c.strip()}" for c in SESSION_COLS.split(","))
    total = db.scalar(f"SELECT COUNT(*) FROM sessions s LEFT JOIN materials m ON m.material_id = s.material_id WHERE {w}",
                      **params)
    rows = db.rows(f"SELECT {cols} FROM sessions s LEFT JOIN materials m ON m.material_id = s.material_id WHERE {w} "
                   "ORDER BY s.started_at DESC, s.session_id DESC LIMIT :lim OFFSET :off", lim=limit, off=offset, **params)
    return jsonify({"items": session_items(rows), "total": int(total or 0)})


@bp.get("/api/session/<int:sid>")
@login_required
def api_session_detail(sid):
    return jsonify(session_item(own_session_or_404(sid), detail=True))


@bp.get("/api/session/<int:sid>/samples")
@login_required
def api_session_samples(sid):
    s = own_session_or_404(sid)
    mx = max(10, min(5000, request.args.get("max", 600, type=int)))
    items, down = downsample(session_samples(sid), mx, s["started_at"].timestamp())
    return jsonify({"items": items, "downsampled": down})


@bp.put("/api/session/<int:sid>/score")
@login_required
def api_session_score(sid):
    own_session_or_404(sid)
    sc, e = parse_score(_body(), required=True)
    if e:
        return e
    db.execute("UPDATE sessions SET correct_count = :c, total_count = :t WHERE session_id = :sid", c=sc[0], t=sc[1],
               sid=sid)
    return jsonify({"ok": True, "score": make_score(*sc)})


@bp.delete("/api/session/<int:sid>/score")
@login_required
def api_session_score_delete(sid):
    own_session_or_404(sid)
    db.execute("UPDATE sessions SET correct_count = NULL, total_count = NULL WHERE session_id = :sid", sid=sid)
    return jsonify({"ok": True})


@bp.delete("/api/session/<int:sid>")
@login_required
def api_session_delete(sid):
    own_session_or_404(sid)
    with db.tx() as c:
        db.execute("UPDATE wrong_notes SET session_id = NULL WHERE session_id = :sid", conn=c, sid=sid)
        db.execute("DELETE FROM eeg_samples WHERE session_id = :sid", conn=c, sid=sid)
        db.execute("DELETE FROM sessions WHERE session_id = :sid", conn=c, sid=sid)
    notify_pipeline()
    forget_summary(sid)
    return jsonify({"ok": True})
