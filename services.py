"""여러 API가 같이 쓰는 계산: 응답 형식 도우미, 세션 EEG 요약, 세션/자료 직렬화, 오답률.

집계 규칙은 backend_handoff/BACKEND_GUIDE.md §6 그대로다.
- 유효 샘플: poor_signal < 50 AND attention > 0
- 상태: ml_label 이 있으면 그것, 없으면 rule_label
- 종료된 세션의 EEG 요약은 바뀌지 않으므로 메모리에 캐시한다
"""
import threading
from collections import defaultdict
from datetime import datetime, timedelta

from flask import jsonify

import config
import db

STATES = ("focus", "relax", "drowsy")
WEEKDAY_KO = ["월", "화", "수", "목", "금", "토", "일"]
CATEGORY_ORDER = ["본문학습", "최다빈출", "최다오답", "최상위", "예상문제"]
CATEGORY_DIFFICULTY = {"본문학습": 1, "최다빈출": 2, "최다오답": 3, "최상위": 4, "예상문제": 3}
RATING_KO = {"good": "집중됨", "soso": "보통", "bad": "집중 안 됨"}


# ─── 기본 도우미 ─────────────────────────────────────────────────────
def now():
    return datetime.now().replace(microsecond=0)


def iso(dt):
    return dt.replace(microsecond=0).isoformat() if dt else None


def r1(v):
    return None if v is None else round(float(v), 1)


def err(status, code, msg, **extra):
    body = {"ok": False, "error": code, "msg": msg}
    body.update(extra)
    return jsonify(body), status


def cat_key(c):
    return CATEGORY_ORDER.index(c) if c in CATEGORY_ORDER else 99


def make_score(correct, total):
    if correct is None or total is None:
        return None
    correct, total = int(correct), int(total)
    wrong = total - correct
    return {"correct_count": correct, "total_count": total, "wrong_count": wrong,
            "wrong_rate": r1(wrong / total * 100), "accuracy": r1(correct / total * 100)}


def weighted_wrong(sessions):
    """문항 수 가중 오답률: Σ오답 / Σ문항 × 100"""
    tot = sum(s["total_count"] for s in sessions if s.get("total_count"))
    if not tot:
        return None
    wrong = sum(s["total_count"] - s["correct_count"] for s in sessions if s.get("total_count"))
    return r1(wrong / tot * 100)


def duration_seconds(s):
    return int(((s["ended_at"] or now()) - s["started_at"]).total_seconds())


def minutes_of(sessions):
    return r1(sum(duration_seconds(s) for s in sessions) / 60) if sessions else 0.0


# ─── 학습 자료 ───────────────────────────────────────────────────────
MATERIAL_COLS = ("material_id, school, grade, subject, textbook, unit, category, title, file_type, "
                 "difficulty, question_count, file_path")


def material_public(m, brief=False):
    if not m:
        return None
    if brief:
        return {"material_id": m["material_id"], "title": m["title"], "category": m["category"],
                "difficulty": int(m["difficulty"]), "unit": m["unit"], "question_count": m["question_count"]}
    return {"material_id": m["material_id"], "school": m["school"], "grade": int(m["grade"]),
            "subject": m["subject"], "textbook": m["textbook"], "unit": m["unit"], "category": m["category"],
            "title": m["title"], "file_type": m["file_type"], "difficulty": int(m["difficulty"]),
            "question_count": m["question_count"], "file_url": f"/materials/file/{m['material_id']}"}


_MAT_CACHE = {"at": 0.0, "map": {}}
_MAT_LOCK = threading.Lock()


def materials_map(force=False):
    """material_id -> row. 자료는 거의 바뀌지 않으므로 30초 캐시"""
    import time
    with _MAT_LOCK:
        if force or time.time() - _MAT_CACHE["at"] > 30:
            _MAT_CACHE["map"] = {m["material_id"]: m for m in db.rows(f"SELECT {MATERIAL_COLS} FROM materials")}
            _MAT_CACHE["at"] = time.time()
        return _MAT_CACHE["map"]


# ─── 세션 EEG 요약 ───────────────────────────────────────────────────
_SUMMARY = {}            # 종료된 세션 sid -> summary
_SUMMARY_LOCK = threading.Lock()


def forget_summary(*sids):
    with _SUMMARY_LOCK:
        for sid in sids:
            _SUMMARY.pop(sid, None)


def _empty_summary():
    by_state = {st: {"count": 0, "ratio": 0.0, "avg_attention": None} for st in STATES}
    return {"total_samples": 0, "valid_samples": 0, "avg_attention": None, "avg_meditation": None,
            "focus_ratio": 0.0, "relax_ratio": 0.0, "drowsy_ratio": 0.0, "dominant_state": "unknown",
            "label_source": "rule", "by_state": by_state, "_hourly": {}, "_att_sum": 0.0}


def eeg_summaries(sessions):
    """sessions: [{session_id, ended_at}] → {sid: summary}. SQL GROUP BY 로 한 번에 계산"""
    out, need = {}, []
    with _SUMMARY_LOCK:
        for s in sessions:
            sid = s["session_id"]
            if s.get("ended_at") and sid in _SUMMARY:
                out[sid] = _SUMMARY[sid]
            else:
                need.append(sid)
    if not need:
        return out
    acc = {sid: _empty_summary() for sid in need}
    for i in range(0, len(need), 500):
        ids = need[i:i + 500]
        for r in db.rows("SELECT session_id, COUNT(*) AS n FROM eeg_samples WHERE session_id IN :ids "
                         "GROUP BY session_id", ids=ids):
            acc[r["session_id"]]["total_samples"] = int(r["n"])
        for r in db.rows(
                "SELECT session_id, COALESCE(ml_label, rule_label) AS st, COUNT(*) AS n, "
                "SUM(attention) AS sa, SUM(meditation) AS sm, SUM(ml_label IS NOT NULL) AS nml "
                "FROM eeg_samples WHERE session_id IN :ids AND poor_signal < 50 AND attention > 0 "
                "GROUP BY session_id, st", ids=ids):
            a = acc[r["session_id"]]
            n = int(r["n"])
            a["valid_samples"] += n
            a["_att_sum"] += float(r["sa"] or 0)
            a["_med_sum"] = a.get("_med_sum", 0.0) + float(r["sm"] or 0)
            if int(r["nml"] or 0):
                a["label_source"] = "ml"
            if r["st"] in STATES:
                a["by_state"][r["st"]]["count"] += n
                a["by_state"][r["st"]]["avg_attention"] = float(r["sa"] or 0) / n
        for r in db.rows(
                "SELECT session_id, FLOOR(MOD(ts + :off, 86400) / 3600) AS h, SUM(attention) AS sa, COUNT(*) AS n "
                "FROM eeg_samples WHERE session_id IN :ids AND poor_signal < 50 AND attention > 0 "
                "GROUP BY session_id, h", ids=ids, off=config.UTC_OFFSET):
            acc[r["session_id"]]["_hourly"][int(r["h"])] = (float(r["sa"]), int(r["n"]))
    ended = {s["session_id"] for s in sessions if s.get("ended_at")}
    for sid, a in acc.items():
        n = a["valid_samples"]
        for st in STATES:
            b = a["by_state"][st]
            b["ratio"] = r1(b["count"] / n * 100) if n else 0.0
            b["avg_attention"] = r1(b["avg_attention"])
        if n:
            a["avg_attention"] = r1(a["_att_sum"] / n)
            a["avg_meditation"] = r1(a.pop("_med_sum", 0.0) / n)
            counts = {st: a["by_state"][st]["count"] for st in STATES}
            a["dominant_state"] = max(STATES, key=lambda st: counts[st]) if any(counts.values()) else "unknown"
        a.pop("_med_sum", None)
        a["focus_ratio"], a["relax_ratio"], a["drowsy_ratio"] = (a["by_state"][st]["ratio"] for st in STATES)
        out[sid] = a
        if sid in ended:
            with _SUMMARY_LOCK:
                if len(_SUMMARY) >= 20000:      # 상한: 오래된 것부터 절반 비움 (수천 세션 규모에서는 닿지 않는다)
                    for k in list(_SUMMARY)[:10000]:
                        _SUMMARY.pop(k, None)
                _SUMMARY[sid] = a
    return out


def eeg_summary(sess):
    return eeg_summaries([sess])[sess["session_id"]]


EEG_BRIEF_KEYS = ("valid_samples", "avg_attention", "focus_ratio", "relax_ratio", "drowsy_ratio", "dominant_state")
EEG_DETAIL_KEYS = ("total_samples", "avg_meditation", "label_source", "by_state")


# ─── 세션 ────────────────────────────────────────────────────────────
SESSION_COLS = ("session_id, user_id, material_id, started_at, ended_at, self_rating, notes, "
                "correct_count, total_count")


def user_sessions(uid, ended=True, extra_where="", **params):
    """사용자 세션 목록 (최신순). ended=True 면 종료된 세션만"""
    where = "user_id = :uid" + (" AND ended_at IS NOT NULL" if ended else "") + extra_where
    return db.rows(f"SELECT {SESSION_COLS} FROM sessions WHERE {where} ORDER BY started_at DESC, session_id DESC",
                   uid=uid, **params)


def get_session(sid):
    return db.row(f"SELECT {SESSION_COLS} FROM sessions WHERE session_id = :sid", sid=sid)


def active_session(uid, conn=None):
    return db.row(f"SELECT {SESSION_COLS} FROM sessions WHERE user_id = :uid AND ended_at IS NULL "
                  "ORDER BY started_at DESC LIMIT 1", conn=conn, uid=uid)


def close_stale_sessions(max_hours=None):
    """브라우저를 닫고 잊은 세션 정리: 시작한 지 max_hours 가 지난 진행 중 세션을 자동 종료한다.
    종료 시각은 마지막 뇌파 샘플 시각(없으면 시작 1분 뒤)으로 두어 실제 학습 시간을 과장하지 않는다.
    자가평가는 비운 채(null) 둔다 — 화면에서는 '자가평가 없음'으로 보이고 모델 학습에는 쓰이지 않는다.
    → 종료한 session_id 목록"""
    max_hours = config.SESSION_MAX_HOURS if max_hours is None else max_hours
    if not max_hours or max_hours <= 0:
        return []
    cut = now() - timedelta(hours=max_hours)
    stale = db.rows("SELECT s.session_id, s.started_at, MAX(e.ts) AS last_ts FROM sessions s "
                    "LEFT JOIN eeg_samples e ON e.session_id = s.session_id "
                    "WHERE s.ended_at IS NULL AND s.started_at < :cut GROUP BY s.session_id, s.started_at", cut=cut)
    closed = []
    for s in stale:
        ended = s["started_at"] + timedelta(minutes=1)
        if s["last_ts"]:
            ended = max(ended, datetime.fromtimestamp(float(s["last_ts"])).replace(microsecond=0))
        ended = min(ended, now())
        n, _ = db.execute("UPDATE sessions SET ended_at = :e, notes = LEFT(CONCAT(notes, ' [자동 종료]'), 500) "
                          "WHERE session_id = :sid AND ended_at IS NULL", e=ended, sid=s["session_id"])
        if n:
            closed.append(s["session_id"])
            forget_summary(s["session_id"])
    return closed


def session_item(sess, summary=None, detail=False, mats=None):
    e = summary or eeg_summary(sess)
    eeg = {k: e[k] for k in EEG_BRIEF_KEYS}
    if detail:
        eeg.update({k: e[k] for k in EEG_DETAIL_KEYS})
    mats = mats if mats is not None else materials_map()
    return {
        "session_id": sess["session_id"],
        "material": material_public(mats.get(sess["material_id"]), brief=True),
        "started_at": iso(sess["started_at"]), "ended_at": iso(sess["ended_at"]),
        "duration_seconds": duration_seconds(sess),
        "self_rating": sess["self_rating"], "notes": sess["notes"] or "",
        "score": make_score(sess["correct_count"], sess["total_count"]),
        "eeg": eeg,
    }


def session_items(sessions, detail=False):
    sums = eeg_summaries(sessions)
    mats = materials_map()
    return [session_item(s, sums[s["session_id"]], detail, mats) for s in sessions]


def sample_state(s):
    if s["poor_signal"] >= 50 or s["attention"] <= 0:
        return "unknown"
    return s.get("ml_label") or s.get("rule_label") or "unknown"


def downsample(raw, mx, t0):
    """균등 구간으로 나눠 구간 평균 attention · 최빈 상태 (계약서 §5 samples)"""
    from collections import Counter

    def pack(chunk):
        valid = [x for x in chunk if x["poor_signal"] < 50 and x["attention"] > 0]
        base = chunk[len(chunk) // 2]
        if valid:
            st = Counter(sample_state(x) for x in valid).most_common(1)[0][0]
            att = round(sum(x["attention"] for x in valid) / len(valid))
            med = round(sum(x["meditation"] for x in valid) / len(valid))
            poor = 0 if len(chunk) > 1 else int(base["poor_signal"])
        else:
            st, att, med, poor = "unknown", 0, 0, int(base["poor_signal"])
        return {"t": max(0, int(base["ts"] - t0)), "timestamp": float(base["ts"]), "attention": int(att),
                "meditation": int(med), "poor_signal": poor, "state": st,
                "rule_label": base["rule_label"], "ml_label": base["ml_label"]}

    if len(raw) <= mx:
        return [pack([x]) for x in raw], False
    step = len(raw) / mx
    return [pack(raw[int(i * step):max(int(i * step) + 1, int((i + 1) * step))]) for i in range(mx)], True


def session_samples(sid):
    return db.rows("SELECT ts, attention, meditation, poor_signal, rule_label, ml_label FROM eeg_samples "
                   "WHERE session_id = :sid ORDER BY ts", sid=sid)


def hourly_merge(summaries):
    hourly = defaultdict(lambda: [0.0, 0])
    for e in summaries:
        for h, (a, n) in e["_hourly"].items():
            hourly[h][0] += a
            hourly[h][1] += n
    return hourly


def weighted_attention(summaries):
    n = sum(e["valid_samples"] for e in summaries)
    if not n:
        return None
    return r1(sum(e["_att_sum"] for e in summaries) / n)
