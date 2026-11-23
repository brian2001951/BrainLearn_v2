"""여러 API가 같이 쓰는 도우미 + 데이터 읽기 함수.

함수 이름과 반환 모양은 mock_server.py 와 똑같이 맞췄다(user_sessions, eeg_summary, session_item ...).
그래서 각 API 코드는 목 서버와 거의 같은 흐름으로 읽힌다.
"""
import math
import os
import statistics
import threading
from collections import defaultdict
from datetime import datetime
from functools import wraps

from flask import abort, jsonify, redirect, request, session, url_for

import config
import db

STATES = ("focus", "relax", "drowsy")
WEEKDAY_KO = ["월", "화", "수", "목", "금", "토", "일"]
CATEGORY_RULES = [("최다빈출", 2), ("최다오답", 3), ("최상위", 4), ("예상문제", 3), ("본문학습", 1)]
CATEGORY_ORDER = ["본문학습", "최다빈출", "최다오답", "최상위", "예상문제"]


# ─── 형식 ─────────────────────────────────────────────────────────────
def iso(dt):
    return dt.replace(microsecond=0).isoformat() if dt else None


def r1(v):
    return None if v is None else round(float(v), 1)


def err(status, code, msg, **extra):
    body = {"ok": False, "error": code, "msg": msg}
    body.update(extra)
    return jsonify(body), status


def classify_material(name):
    for cat, diff in CATEGORY_RULES:
        if cat in name:
            return cat, diff
    return "본문학습", 1


def make_score(correct, total):
    if correct is None or total is None:
        return None
    wrong = total - correct
    return {"correct_count": correct, "total_count": total, "wrong_count": wrong,
            "wrong_rate": r1(wrong / total * 100), "accuracy": r1(correct / total * 100)}


def weighted_wrong(sessions):
    """여러 세션 오답률 = Σ오답 / Σ문항 (문항 수 가중)"""
    tot = sum(s["total_count"] for s in sessions if s.get("total_count"))
    if not tot:
        return None
    wrong = sum(s["total_count"] - s["correct_count"] for s in sessions if s.get("total_count"))
    return r1(wrong / tot * 100)


def pearson(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    if not sxx or not syy:
        return None
    slope = sxy / sxx
    return {"n": n, "r": round(sxy / math.sqrt(sxx * syy), 2), "slope": round(slope, 3), "intercept": round(my - slope * mx, 2)}


def duration_s(s):
    return int(((s.get("ended_at") or datetime.now()) - s["started_at"]).total_seconds())


# ─── 인증 ─────────────────────────────────────────────────────────────
def current_uid():
    uid = session.get("user_id")
    if not uid:
        return None
    if getattr(request, "_bl_uid_checked", None) != uid:
        if not db.scalar("SELECT 1 FROM users WHERE user_id = :u", u=uid):
            session.clear()
            return None
        request._bl_uid_checked = uid
    return uid


def login_required(fn):
    @wraps(fn)
    def wrap(*a, **kw):
        if not current_uid():
            if request.path.startswith("/api/"):
                return err(401, "unauthorized", "로그인이 필요합니다")
            return redirect(url_for("login", next=request.full_path.rstrip("?")))
        return fn(*a, **kw)
    return wrap


# ─── 사용자 ───────────────────────────────────────────────────────────
def get_user(uid):
    return db.one("SELECT * FROM users WHERE user_id = :u", u=uid)


def user_public(u):
    return {"user_id": u["user_id"], "username": u["username"], "created_at": iso(u["created_at"]),
            "display_name": u.get("display_name") or "", "school": u.get("school") or "", "grade": u.get("grade"),
            "daily_goal_minutes": u.get("daily_goal_minutes", 60), "session_minutes": u.get("session_minutes", 30),
            "onboarded": bool(u.get("onboarded"))}


# ─── 학습 자료 (22개 남짓이라 메모리에 둔다) ───────────────────────────
MATERIALS = {}
_mat_lock = threading.Lock()


def load_materials():
    rows = db.rows("SELECT * FROM materials")
    with _mat_lock:
        MATERIALS.clear()
        for m in rows:
            m["_path"] = os.path.join(config.BASE_DIR, *m["file_path"].replace("\\", "/").split("/"))
            m["_key"] = m.pop("file_key")
            MATERIALS[m["material_id"]] = m
    return len(MATERIALS)


PUBLIC_MAT_KEYS = ("material_id", "school", "grade", "subject", "textbook", "unit", "category", "title",
                   "file_type", "difficulty", "question_count")


def material_public(m, brief=False):
    if not m:
        return None
    if brief:
        return {k: m[k] for k in ("material_id", "title", "category", "difficulty", "unit", "question_count")}
    out = {k: m[k] for k in PUBLIC_MAT_KEYS}
    out["file_url"] = f"/materials/file/{m['material_id']}"
    return out


# ─── 세션 ─────────────────────────────────────────────────────────────
SESS_COLS = "session_id, user_id, material_id, started_at, ended_at, self_rating, notes, correct_count, total_count"


def user_sessions(uid, ended=True):
    """최신순"""
    cond = "AND ended_at IS NOT NULL" if ended else ""
    return db.rows(f"SELECT {SESS_COLS} FROM sessions WHERE user_id = :u {cond} ORDER BY started_at DESC, session_id DESC", u=uid)


def active_session(uid):
    return db.one(f"SELECT {SESS_COLS} FROM sessions WHERE user_id = :u AND ended_at IS NULL "
                  "ORDER BY started_at DESC LIMIT 1", u=uid)


def get_session(sid):
    return db.one(f"SELECT {SESS_COLS} FROM sessions WHERE session_id = :s", s=sid)


def own_session_or_404(sid):
    s = get_session(sid)
    if not s or s["user_id"] != current_uid():
        abort(404)
    return s


# ─── EEG 요약 (SQL 집계, 끝난 세션은 캐시) ─────────────────────────────
SUMMARY_CACHE = {}
_cache_lock = threading.Lock()


def forget_summary(*sids):
    with _cache_lock:
        for sid in sids:
            SUMMARY_CACHE.pop(sid, None)


def _empty_summary():
    return {"total_samples": 0, "valid_samples": 0, "avg_attention": None, "avg_meditation": None,
            "focus_ratio": 0.0, "relax_ratio": 0.0, "drowsy_ratio": 0.0, "dominant_state": "unknown",
            "label_source": "rule",
            "by_state": {st: {"count": 0, "ratio": 0.0, "avg_attention": None} for st in STATES}, "_hourly": {}}


def summaries(sessions):
    """세션 dict 목록 → {session_id: 요약}. 한 번에 GROUP BY 쿼리 3개."""
    out, need = {}, []
    with _cache_lock:
        for s in sessions:
            c = SUMMARY_CACHE.get(s["session_id"])
            if c is not None:
                out[s["session_id"]] = c
            else:
                need.append(s)
    if not need:
        return out
    ids = [s["session_id"] for s in need]
    totals = {r["session_id"]: r["n"] for r in db.rows(
        "SELECT session_id, COUNT(*) n FROM eeg_samples WHERE session_id IN :ids GROUP BY session_id", ids=ids)}
    groups = db.rows(
        "SELECT session_id, COALESCE(ml_label, rule_label) st, COUNT(*) n, SUM(attention) sa, SUM(meditation) sm, "
        "SUM(ml_label IS NOT NULL) mlc FROM eeg_samples "
        "WHERE session_id IN :ids AND poor_signal < 50 AND attention > 0 GROUP BY session_id, st", ids=ids)
    hours = db.rows(
        "SELECT session_id, HOUR(FROM_UNIXTIME(ts)) h, SUM(attention) sa, COUNT(*) n FROM eeg_samples "
        "WHERE session_id IN :ids AND poor_signal < 50 AND attention > 0 GROUP BY session_id, h", ids=ids)
    by_sid = defaultdict(list)
    for g in groups:
        by_sid[g["session_id"]].append(g)
    hr_sid = defaultdict(dict)
    for h in hours:
        hr_sid[h["session_id"]][int(h["h"])] = (float(h["sa"]), int(h["n"]))

    for s in need:
        sid = s["session_id"]
        e = _empty_summary()
        e["total_samples"] = int(totals.get(sid, 0))
        gs = by_sid.get(sid, [])
        n = sum(int(g["n"]) for g in gs)
        if n:
            sa = sum(float(g["sa"]) for g in gs)
            sm = sum(float(g["sm"]) for g in gs)
            e["valid_samples"] = n
            e["avg_attention"] = r1(sa / n)
            e["avg_meditation"] = r1(sm / n)
            for g in gs:
                if g["st"] in STATES:
                    e["by_state"][g["st"]] = {"count": int(g["n"]), "ratio": r1(int(g["n"]) / n * 100),
                                              "avg_attention": r1(float(g["sa"]) / int(g["n"]))}
            for st in STATES:
                e[f"{st}_ratio"] = e["by_state"][st]["ratio"]
            e["dominant_state"] = max(STATES, key=lambda st: e["by_state"][st]["count"])
            e["label_source"] = "ml" if any(int(g["mlc"] or 0) for g in gs) else "rule"
        e["_hourly"] = hr_sid.get(sid, {})
        out[sid] = e
        if s.get("ended_at"):
            with _cache_lock:
                SUMMARY_CACHE[sid] = e
    return out


def eeg_summary(sess):
    return summaries([sess])[sess["session_id"]]


def session_item(sess, detail=False, summ=None):
    e = summ or eeg_summary(sess)
    eeg = {k: e[k] for k in ("valid_samples", "avg_attention", "focus_ratio", "relax_ratio", "drowsy_ratio", "dominant_state")}
    if detail:
        eeg.update({k: e[k] for k in ("total_samples", "avg_meditation", "label_source", "by_state")})
    return {
        "session_id": sess["session_id"],
        "material": material_public(MATERIALS.get(sess.get("material_id")), brief=True),
        "started_at": iso(sess["started_at"]), "ended_at": iso(sess.get("ended_at")),
        "duration_seconds": duration_s(sess),
        "self_rating": sess.get("self_rating"), "notes": sess.get("notes") or "",
        "score": make_score(sess.get("correct_count"), sess.get("total_count")),
        "eeg": eeg,
    }


def session_samples(sid):
    return db.rows("SELECT ts, attention, meditation, poor_signal, rule_label, ml_label FROM eeg_samples "
                   "WHERE session_id = :s ORDER BY ts", s=sid)


def sample_state(x):
    if x["poor_signal"] >= 50:
        return "unknown"
    return x.get("ml_label") or x.get("rule_label") or "unknown"


# ─── 오답노트 ─────────────────────────────────────────────────────────
def user_wrongnotes(uid):
    return db.rows("SELECT * FROM wrong_notes WHERE user_id = :u ORDER BY created_at DESC, wrongnote_id DESC", u=uid)


def wrong_public(w):
    m = MATERIALS.get(w["material_id"])
    return {"wrongnote_id": w["wrongnote_id"], "material": material_public(m, brief=True) if m else None,
            "session_id": w["session_id"], "question_num": w["question_num"], "eeg_state": w["eeg_state"],
            "attention": w["attention"], "note": w["note"] or "", "is_resolved": bool(w["is_resolved"]),
            "created_at": iso(w["created_at"]), "resolved_at": iso(w["resolved_at"])}
