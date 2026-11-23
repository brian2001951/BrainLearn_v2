"""
BrainLearn Mock Server
======================
API_CONTRACT.md를 그대로 구현한 프론트엔드 개발용 목(mock) 서버.

- MySQL, MindWave 헤드셋 없이 모든 화면을 실제처럼 돌려볼 수 있다.
- 데이터는 mock_data.pkl 파일에 저장되어 서버를 껐다 켜도 유지된다.
- 처음에는 빈 상태로 시작한다. 시연용 기록이 필요하면 설정 → 개발자 도구 → "데모 기록 넣기".
- EEG는 시뮬레이터가 1Hz로 생성한다. 설정 → 개발자 도구에서 상태를 바꿀 수 있다.

실행:
    pip install flask flask-socketio
    python mock_server.py             # http://localhost:5000
    python mock_server.py --demo      # demo / demo1234 계정 + 3주치 시연 기록 생성
    python mock_server.py --reset     # 저장된 데이터 삭제 후 빈 상태로 시작

실제 백엔드(app.py)는 이 파일과 같은 라우트·응답 형식으로 구현하면 프론트 수정 없이 교체된다.
"""

import argparse
import csv
import io
import math
import os
import pickle
import random
import re
import statistics
import threading
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from functools import wraps

from flask import Flask, jsonify, redirect, render_template, request, send_file, session, url_for, abort, Response
from flask_socketio import SocketIO, join_room
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MATERIAL_ROOT = os.path.join(BASE_DIR, "static", "materials")
DATA_FILE = os.path.join(BASE_DIR, "mock_data.pkl")

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "mock-dev-secret")
app.config["JSON_AS_ASCII"] = False
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=14)
app.json.ensure_ascii = False
socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")

LOCK = threading.RLock()
RNG = random.Random(7)

STATES = ("focus", "relax", "drowsy")
WEEKDAY_KO = ["월", "화", "수", "목", "금", "토", "일"]


def iso(dt):
    return dt.replace(microsecond=0).isoformat() if dt else None


def r1(v):
    return None if v is None else round(float(v), 1)


def err(status, code, msg, **extra):
    body = {"ok": False, "error": code, "msg": msg}
    body.update(extra)
    return jsonify(body), status


# ════════════════════════════════════════════════════════════════════
#  In-memory store
# ════════════════════════════════════════════════════════════════════
DB = {
    "users": {},          # uid -> {user_id, username, pw, created_at}
    "materials": {},      # mid -> material dict (+ _path)
    "sessions": {},       # sid -> session dict
    "samples": {},        # sid -> [sample]
    "wrongnotes": {},     # wid -> wrongnote dict
    "models": {},         # uid -> {active, importance, training}
    "tokens": {},         # uid -> {token_hash, created_at, last_seen}  (EEG 브리지 기기 토큰, 계약서 §12)
    "seq": Counter(),
}
SUMMARY_CACHE = {}      # sid -> eeg summary (종료된 세션만)


def next_id(kind):
    DB["seq"][kind] += 1
    return DB["seq"][kind]


# ─── 파일 저장 (서버 재시작해도 유지) ─────────────────────────
_dirty = threading.Event()


def mark_dirty():
    _dirty.set()


def save_db():
    with LOCK:
        snap = {k: DB[k] for k in DB}
        data = pickle.dumps(snap, protocol=pickle.HIGHEST_PROTOCOL)
    tmp = DATA_FILE + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, DATA_FILE)


def load_db():
    if not os.path.exists(DATA_FILE):
        return False
    try:
        with open(DATA_FILE, "rb") as f:
            snap = pickle.load(f)
        DB.update(snap)
        DB.setdefault("tokens", {})
        return True
    except Exception as e:  # pragma: no cover
        print(f"[DATA] 저장 파일을 읽지 못해 빈 상태로 시작합니다: {e}")
        return False


def saver_loop():
    while True:
        _dirty.wait()
        time.sleep(3)
        _dirty.clear()
        try:
            save_db()
        except Exception as e:  # pragma: no cover
            print("[DATA] 저장 실패:", e)


def reset_db():
    with LOCK:
        for k in ("users", "sessions", "samples", "wrongnotes", "models", "tokens"):
            DB[k].clear()
        for k in list(DB["seq"]):
            if k != "material":
                DB["seq"][k] = 0
        SUMMARY_CACHE.clear()
    mark_dirty()


# ════════════════════════════════════════════════════════════════════
#  Materials
# ════════════════════════════════════════════════════════════════════
CATEGORY_RULES = [
    ("최다빈출", 2), ("최다오답", 3), ("최상위", 4), ("예상문제", 3), ("본문학습", 1),
]
CATEGORY_ORDER = ["본문학습", "최다빈출", "최다오답", "최상위", "예상문제"]

FALLBACK_FILES = [
    "본문학습 3.Lets Live in Harmony_능률오선영_영어Ⅰ_step1.단어장.pdf",
    "본문학습 3.Lets Live in Harmony_능률오선영_영어Ⅰ_step6.영작하기.pdf",
] + [f"2022개정2026년_영어I_NE능률오선영_3과_본문10단계 워크북 {i} {n}_단계별.pdf" for i, n in enumerate(
    ["본문해석지", "빈칸연습우리말", "빈칸연습영문", "해석연습", "동사형 연습", "어법 선택형 연습", "어색한 곳 찾기 연습", "순서배열 연습", "영작 연습"], 1)] + [
    f"최다빈출 공략 3.Lets Live in Harmony0{i}_능률오선영 영어Ⅰ 20문제 Q.pdf" for i in (1, 2, 3)] + [
    f"최다오답 공략 3.Lets Live in Harmony0{i}_능률오선영 영어Ⅰ 20문제 Q.pdf" for i in (1, 2)] + [
    f"최상위 공략 3.Lets Live in Harmony0{i}_능률오선영 영어Ⅰ 15문제 Q.pdf" for i in (1, 2)] + [
    f"2022개정2026년_영어I_NE능률오선영_3과_예상문제 {i}회.pdf" for i in (1, 2, 3, 4)]


def classify_material(fname):
    for cat, diff in CATEGORY_RULES:
        if cat in fname:
            return cat, diff
    return "본문학습", 1


def clean_title(fname):
    """파일명 → 화면용 제목. 카테고리는 별도 필드로 보여주므로 제목에서 뺀다."""
    name = os.path.splitext(fname)[0]
    name = re.sub(r"^\[[^\]]+\]\s*", "", name)
    m = re.search(r"워크북\s*(\d+)\s*(.+?)(_단계별)?$", name)
    if m:
        return f"본문 워크북 {m.group(1)} · {m.group(2).strip()}"
    m = re.search(r"예상문제\s*(\d+)\s*회", name)
    if m:
        return f"3과 예상문제 {m.group(1)}회"
    m = re.search(r"step\s*(\d+)\.?\s*(.+)$", name, re.I)
    if m:
        return f"Let's Live in Harmony · Step{m.group(1)} {m.group(2).strip()}"
    m = re.search(r"Harmony\s*\(?(\d+)\)?", name)
    if m:
        q = re.search(r"(\d+)\s*문제", name)
        return f"Let's Live in Harmony · {int(m.group(1)):02d}회" + (f" ({q.group(1)}문항)" if q else "")
    name = re.sub(r"^(본문학습|최다빈출 공략|최다오답 공략|최상위 공략)\s*", "", name)
    return name.replace("_", " ").strip()


def load_materials():
    files = []
    if os.path.isdir(MATERIAL_ROOT):
        for root, _, names in os.walk(MATERIAL_ROOT):
            for n in sorted(names):
                if n.lower().endswith((".pdf", ".png", ".jpg", ".jpeg")):
                    files.append(os.path.join(root, n))
    if not files:
        files = [None] * len(FALLBACK_FILES)
        names = FALLBACK_FILES
    else:
        names = [os.path.basename(f) for f in files]

    items = []
    for path, fname in zip(files, names):
        cat, diff = classify_material(fname)
        m = re.search(r"(\d+)\s*문제", fname)
        qc = int(m.group(1)) if m else None
        ext = fname.lower().rsplit(".", 1)[-1]
        items.append({
            "school": "서원고", "grade": 2, "subject": "영어", "textbook": "능률(오선영)",
            "unit": "3.Lets_Live_in_Harmony", "category": cat, "title": clean_title(fname),
            "file_type": "pdf" if ext == "pdf" else "image", "difficulty": diff,
            "question_count": qc, "_path": path, "_key": fname,
        })
    items.sort(key=lambda x: (CATEGORY_ORDER.index(x["category"]), x["title"]))
    # 이미 저장된 자료는 같은 id 유지 (파일명 기준) — 기록이 다른 자료로 꼬이지 않게
    known = {m.get("_key"): mid for mid, m in DB["materials"].items()}
    for it, fname in zip(items, [it["_key"] for it in items]):
        mid = known.get(fname)
        if mid is None:
            mid = next_id("material")
        it["material_id"] = mid
        it["file_url"] = f"/materials/file/{mid}"
        DB["materials"][mid] = it


def material_public(m, brief=False):
    if not m:
        return None
    if brief:
        return {k: m[k] for k in ("material_id", "title", "category", "difficulty", "unit", "question_count")}
    return {k: v for k, v in m.items() if not k.startswith("_")}


def placeholder_pdf(title):
    """외부 라이브러리 없이 1페이지짜리 안내 PDF 생성"""
    text = "BrainLearn mock material - put real PDFs under static/materials/"
    stream = f"BT /F1 16 Tf 60 760 Td ({text}) Tj ET\nBT /F1 12 Tf 60 730 Td (material id: {title}) Tj ET"
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offs = "%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offs)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF"
    return out.encode("latin-1")


# ════════════════════════════════════════════════════════════════════
#  EEG generation (simulator + seed)
# ════════════════════════════════════════════════════════════════════
STATE_ATT = {"focus": 76, "relax": 53, "drowsy": 29}
STATE_MED = {"focus": 48, "relax": 64, "drowsy": 57}
BASE_POWER = {"delta": 180000, "theta": 52000, "lowAlpha": 16000, "highAlpha": 12000,
              "lowBeta": 11000, "highBeta": 9000, "lowGamma": 4200, "highGamma": 2100}
STATE_POWER = {
    "focus":  {"theta": 0.75, "delta": 0.8, "lowBeta": 1.3, "highBeta": 1.45, "lowGamma": 1.2},
    "relax":  {"lowAlpha": 1.4, "highAlpha": 1.35, "highBeta": 0.95},
    "drowsy": {"theta": 1.5, "delta": 1.6, "lowAlpha": 1.15, "highBeta": 0.65, "lowBeta": 0.75},
}


def rule_state(attention, poor):
    if poor >= 50 or attention == 0:
        return "unknown"
    if poor > 25:
        return "focus" if attention >= 55 else "relax" if attention >= 30 else "drowsy"
    return "focus" if attention >= 65 else "relax" if attention >= 40 else "drowsy"


def gen_power(state, rng):
    mult = STATE_POWER.get(state, {})
    return {k: int(v * mult.get(k, 1.0) * math.exp(rng.gauss(0, 0.35))) for k, v in BASE_POWER.items()}


class Walker:
    """상태 목표값으로 천천히 수렴하는 랜덤워크"""

    def __init__(self, rng):
        self.rng = rng
        self.att = 50.0
        self.med = 50.0

    def step(self, state):
        ta, tm = STATE_ATT.get(state, 50), STATE_MED.get(state, 50)
        self.att += (ta - self.att) * 0.12 + self.rng.gauss(0, 6)
        self.med += (tm - self.med) * 0.1 + self.rng.gauss(0, 5)
        self.att = max(1, min(100, self.att))
        self.med = max(1, min(100, self.med))
        return int(round(self.att)), int(round(self.med))


def gen_session_samples(start_ts, seconds, mix, poor_rate, rng, ml_active):
    """mix: {'focus': .5, 'relax': .3, 'drowsy': .2} — 세그먼트 단위로 상태 전환 + 후반 피로"""
    out, walker = [], Walker(rng)
    t, state, left = 0, rng.choices(STATES, weights=[mix[s] for s in STATES])[0], rng.randint(40, 160)
    while t < seconds:
        if left <= 0:
            progress = t / seconds
            w = [mix["focus"] * (1.15 - 0.5 * progress), mix["relax"], mix["drowsy"] * (0.6 + 1.0 * progress)]
            state = rng.choices(STATES, weights=w)[0]
            left = rng.randint(30, 180)
        att, med = walker.step(state)
        poor = 0 if rng.random() > poor_rate else rng.choice([26, 51, 80, 200])
        rl = rule_state(att, poor)
        ml = None
        if ml_active and rl != "unknown":
            ml = state if rng.random() < 0.82 else rl
        out.append({
            "timestamp": start_ts + t, "attention": att if poor < 200 else 0, "meditation": med if poor < 200 else 0,
            "poor_signal": poor, "rule_label": rl, "ml_label": ml, **gen_power(state, rng),
        })
        t += 1
        left -= 1
    return out


# ════════════════════════════════════════════════════════════════════
#  Session summaries
# ════════════════════════════════════════════════════════════════════
def sample_state(s):
    if s["poor_signal"] >= 50:
        return "unknown"
    return s.get("ml_label") or s.get("rule_label") or "unknown"


def eeg_summary(sid):
    sess = DB["sessions"].get(sid)
    if sess and sess.get("ended_at") and sid in SUMMARY_CACHE:
        return SUMMARY_CACHE[sid]
    samples = DB["samples"].get(sid, [])
    valid = [s for s in samples if s["poor_signal"] < 50 and s["attention"] > 0]
    by = defaultdict(list)
    hourly = defaultdict(lambda: [0.0, 0])
    for s in valid:
        by[sample_state(s)].append(s["attention"])
        h = datetime.fromtimestamp(s["timestamp"]).hour
        hourly[h][0] += s["attention"]
        hourly[h][1] += 1
    n = len(valid)
    by_state = {}
    for st in STATES:
        arr = by.get(st, [])
        by_state[st] = {"count": len(arr), "ratio": r1(len(arr) / n * 100) if n else 0.0,
                        "avg_attention": r1(statistics.fmean(arr)) if arr else None}
    dom = max(STATES, key=lambda st: by_state[st]["count"]) if n else "unknown"
    out = {
        "total_samples": len(samples), "valid_samples": n,
        "avg_attention": r1(statistics.fmean(s["attention"] for s in valid)) if n else None,
        "avg_meditation": r1(statistics.fmean(s["meditation"] for s in valid)) if n else None,
        "focus_ratio": by_state["focus"]["ratio"], "relax_ratio": by_state["relax"]["ratio"],
        "drowsy_ratio": by_state["drowsy"]["ratio"], "dominant_state": dom,
        "label_source": "ml" if any(s.get("ml_label") for s in valid) else "rule",
        "by_state": by_state, "_hourly": {h: v for h, v in hourly.items()},
    }
    if sess and sess.get("ended_at"):
        SUMMARY_CACHE[sid] = out
    return out


def make_score(correct, total):
    if correct is None or total is None:
        return None
    wrong = total - correct
    return {"correct_count": correct, "total_count": total, "wrong_count": wrong,
            "wrong_rate": r1(wrong / total * 100), "accuracy": r1(correct / total * 100)}


def session_item(sess, detail=False):
    e = eeg_summary(sess["session_id"])
    eeg = {k: e[k] for k in ("valid_samples", "avg_attention", "focus_ratio", "relax_ratio", "drowsy_ratio", "dominant_state")}
    if detail:
        eeg.update({k: e[k] for k in ("total_samples", "avg_meditation", "label_source", "by_state")})
    started, ended = sess["started_at"], sess.get("ended_at")
    dur = int(((ended or datetime.now()) - started).total_seconds())
    return {
        "session_id": sess["session_id"],
        "material": material_public(DB["materials"].get(sess.get("material_id")), brief=True),
        "started_at": iso(started), "ended_at": iso(ended), "duration_seconds": dur,
        "self_rating": sess.get("self_rating"), "notes": sess.get("notes") or "",
        "score": make_score(sess.get("correct_count"), sess.get("total_count")),
        "eeg": eeg,
    }


def user_sessions(uid, ended=True):
    out = [s for s in DB["sessions"].values() if s["user_id"] == uid and (not ended or s.get("ended_at"))]
    out.sort(key=lambda s: s["started_at"], reverse=True)
    return out


def active_session(uid):
    for s in DB["sessions"].values():
        if s["user_id"] == uid and not s.get("ended_at"):
            return s
    return None


def weighted_wrong(sessions):
    tot = sum(s["total_count"] for s in sessions if s.get("total_count"))
    if not tot:
        return None
    wrong = sum(s["total_count"] - s["correct_count"] for s in sessions if s.get("total_count"))
    return r1(wrong / tot * 100)


# ════════════════════════════════════════════════════════════════════
#  Model status (mock)
# ════════════════════════════════════════════════════════════════════
FEATURE_LABELS = {
    "theta_beta_ratio": "θ/β 비율", "attention_mean": "집중지수 평균", "alpha_rel": "α 상대파워",
    "high_beta_rel": "고β 상대파워", "attention_std": "집중지수 변동", "meditation_mean": "안정지수 평균",
    "delta_rel": "δ 상대파워", "session_progress": "세션 진행도",
}
REQUIRED_SESSIONS = 6
ML_MIN_ACCURACY = 50.0   # 실시간 적용 기준 (실제 백엔드의 ML_MIN_ACCURACY 와 같은 의미)


def model_status(uid):
    rated = [s for s in user_sessions(uid) if s.get("self_rating")]
    ratings = Counter(s["self_rating"] for s in rated)
    ready = len(rated) >= REQUIRED_SESSIONS and len([k for k in ratings if ratings[k]]) >= 2
    m = DB["models"].setdefault(uid, {"active": None, "training": False})
    if ready:
        msg = "모델이 활성화되어 있습니다" if m["active"] else "학습 조건 충족 — 다음 세션 종료 시 모델이 생성됩니다"
    elif len(rated) < REQUIRED_SESSIONS:
        msg = f"자가평가 세션 {REQUIRED_SESSIONS - len(rated)}개를 더 완료하면 개인화 모델이 생성됩니다"
    else:
        msg = "서로 다른 자가평가(집중됨/보통/집중 안 됨)가 2가지 이상 필요합니다"
    imp = []
    if m["active"]:
        raw = m.get("importance_raw") or {}
        tot = sum(raw.values()) or 1
        imp = [{"feature": k, "label": FEATURE_LABELS.get(k, k), "value": round(v / tot, 3)}
               for k, v in sorted(raw.items(), key=lambda kv: -kv[1])]
    active = None
    if m["active"]:
        active = dict(m["active"])
        # 실시간 적용 여부 (실제 백엔드 정책과 동일): 기준 정확도 이상 + 다수 클래스 기준선 초과
        base = active.get("baseline_accuracy")
        ok = active["cv_accuracy"] >= ML_MIN_ACCURACY and (base is None or active["cv_accuracy"] > base)
        active.setdefault("window_accuracy", None)
        active.setdefault("baseline_accuracy", None)
        active["min_accuracy"] = ML_MIN_ACCURACY
        active["in_use"] = ok
        active["reason"] = None if ok else f"검증 정확도({active['cv_accuracy']}%)가 기준({ML_MIN_ACCURACY:g}%)보다 낮아요"
        if ready and not ok:
            msg = active["reason"] + " — 실시간 상태는 기본 분류를 써요. 세션이 쌓이면 자동으로 다시 학습해요"
        elif ready:
            msg = "모델이 활성화되어 실시간 상태 판단에 쓰이고 있어요"
    return {
        "active": active, "importance": imp, "training": m["training"],
        "progress": {"labeled_sessions": len(rated), "required_sessions": REQUIRED_SESSIONS,
                     "ratings": {k: ratings.get(k, 0) for k in ("good", "soso", "bad")},
                     "ready": ready, "message": msg},
    }


def train_model(uid, delay=2.5):
    m = DB["models"].setdefault(uid, {"active": None, "training": False})
    m["training"] = True

    def work():
        time.sleep(delay)
        with LOCK:
            rated = [s for s in user_sessions(uid) if s.get("self_rating")]
            samples = sum(eeg_summary(s["session_id"])["valid_samples"] for s in rated)
            base = m["active"]["cv_accuracy"] if m["active"] else 58.0
            acc = round(min(84.0, base + RNG.uniform(-1.5, 3.0)), 1)
            labels = Counter(s["self_rating"] for s in rated)
            baseline = round(max(labels.values()) / max(1, len(rated)) * 100, 1)
            m["active"] = {"trained_at": iso(datetime.now()), "sessions": len(rated), "samples": samples,
                           "cv_accuracy": acc, "classes": ["focus", "relax", "drowsy"],
                           "window_accuracy": round(acc - RNG.uniform(4.0, 9.0), 1), "baseline_accuracy": baseline}
            m["importance_raw"] = {k: RNG.uniform(0.3, 1.0) * w for k, w in zip(FEATURE_LABELS, [3.0, 2.6, 2.0, 1.8, 1.3, 1.1, 0.8, 0.6])}
            m["training"] = False
        socketio.emit("model_updated", {"user_id": uid, "cv_accuracy": acc, "trained_at": m["active"]["trained_at"]})

    threading.Thread(target=work, daemon=True).start()


# ════════════════════════════════════════════════════════════════════
#  Seed demo data
# ════════════════════════════════════════════════════════════════════
def new_user(username, password, created_at=None):
    uid = next_id("user")
    DB["users"][uid] = {"user_id": uid, "username": username, "pw": generate_password_hash(password),
                        "created_at": created_at or datetime.now(),
                        "display_name": "", "school": "", "grade": None,
                        "daily_goal_minutes": 60, "session_minutes": 30, "onboarded": False}
    mark_dirty()
    return uid


def ensure_demo_user():
    """--demo: demo/demo1234 계정과 시연 기록 생성 (이미 있으면 그대로)"""
    if any(u["username"] == "demo" for u in DB["users"].values()):
        return
    uid = new_user("demo", "demo1234", datetime.now() - timedelta(days=30))
    DB["users"][uid].update({"display_name": "데모", "school": "서원고", "grade": 2, "onboarded": True})
    seed_demo(uid)


def seed_demo(uid):
    """해당 계정에 3주치 시연용 학습 기록을 넣는다 (설정 → 개발자 도구)"""
    rng = random.Random(42 + uid)
    mats = list(DB["materials"].values())
    scored_mats = [m for m in mats if m["question_count"] or m["category"] == "예상문제"]
    now = datetime.now()
    plan_days = [20, 19, 17, 16, 15, 13, 12, 11, 10, 9, 8, 6, 5, 4, 4, 3, 2, 1, 1, 0]
    model_on_after = 6

    for i, d in enumerate(plan_days):
        hour = rng.choice([16, 19, 20, 20, 21, 21, 22, 23]) if d else max(0, min(now.hour - 1, 21))
        start = (now - timedelta(days=d)).replace(hour=hour, minute=rng.randint(0, 50), second=0, microsecond=0)
        if d == 0 and start > now - timedelta(minutes=60):
            start = now - timedelta(minutes=rng.randint(70, 110))
        minutes = rng.randint(16, 44)
        # 날이 갈수록 집중이 늘어나는 성장 곡선 + 밤 늦게는 졸음
        growth = i / len(plan_days)
        late = 1.0 if hour >= 22 else 0.0
        f = 0.28 + 0.3 * growth + rng.uniform(-0.12, 0.12) - 0.15 * late
        dr = 0.25 - 0.12 * growth + rng.uniform(-0.06, 0.08) + 0.18 * late
        f, dr = max(0.08, f), max(0.05, dr)
        mix = {"focus": f, "relax": max(0.1, 1 - f - dr), "drowsy": dr}
        mat = rng.choice(scored_mats if rng.random() < 0.8 else mats)
        sid = next_id("session")
        samples = gen_session_samples(start.timestamp(), minutes * 60, mix, 0.04, rng, ml_active=i >= model_on_after)
        DB["samples"][sid] = samples
        sess = {"session_id": sid, "user_id": uid, "material_id": mat["material_id"], "started_at": start,
                "ended_at": start + timedelta(minutes=minutes), "notes": "", "correct_count": None, "total_count": None}
        DB["sessions"][sid] = sess
        summ = eeg_summary(sid)
        att = summ["avg_attention"] or 50
        sess["self_rating"] = "good" if summ["focus_ratio"] >= 45 else "bad" if summ["drowsy_ratio"] >= 28 else "soso"
        if rng.random() < 0.15:
            sess["self_rating"] = rng.choice(["good", "soso", "bad"])
        if (mat["question_count"] or mat["category"] == "예상문제") and rng.random() < 0.88:
            total = mat["question_count"] or 20
            wrong_rate = max(0.0, min(0.85, 0.62 - 0.0075 * att + 0.06 * (mat["difficulty"] - 2) + rng.gauss(0, 0.06)))
            correct = total - int(round(total * wrong_rate))
            sess["correct_count"], sess["total_count"] = correct, total
            # 오답노트 시드
            n_wrong = total - correct
            if n_wrong and rng.random() < 0.6:
                for q in rng.sample(range(1, total + 1), k=min(n_wrong, rng.randint(1, 3))):
                    wid = next_id("wrongnote")
                    resolved = d > 7 and rng.random() < 0.6
                    DB["wrongnotes"][wid] = {
                        "wrongnote_id": wid, "user_id": uid, "material_id": mat["material_id"], "session_id": sid,
                        "question_num": q, "eeg_state": rng.choices(STATES, weights=[mix[s] for s in STATES])[0],
                        "attention": rng.randint(22, 85), "is_resolved": resolved,
                        "note": rng.choice(["", "", "관계대명사 what 용법", "빈칸 추론 — 근거 문장 못 찾음", "어법: 수일치", "순서배열 연결어 놓침"]),
                        "created_at": sess["ended_at"], "resolved_at": sess["ended_at"] + timedelta(days=2) if resolved else None,
                    }
        if i == model_on_after - 1:
            DB["models"][uid] = {"active": None, "training": False}
    # 시연 계정의 모델은 학습된 상태로
    m = DB["models"].setdefault(uid, {"active": None, "training": False})
    rated = [s for s in user_sessions(uid) if s.get("self_rating")]
    labels = Counter(s["self_rating"] for s in rated)
    m["active"] = {"trained_at": iso(now - timedelta(days=1, hours=2)), "sessions": len(rated) - 2,
                   "samples": sum(eeg_summary(s["session_id"])["valid_samples"] for s in rated[2:]),
                   "cv_accuracy": 68.4, "classes": ["focus", "relax", "drowsy"],
                   "window_accuracy": 57.2, "baseline_accuracy": round(max(labels.values()) / max(1, len(rated)) * 100, 1)}
    m["importance_raw"] = dict(zip(FEATURE_LABELS, [0.21, 0.18, 0.15, 0.13, 0.11, 0.09, 0.08, 0.05]))
    mark_dirty()


# ════════════════════════════════════════════════════════════════════
#  EEG simulator thread
# ════════════════════════════════════════════════════════════════════
COACHING = {
    "focus": ["집중 상태 최고조! 지금이 고난도 문제 도전 타이밍이에요 🔥", "뇌파가 활성화되어 있어요. 어려운 내용을 지금 공략하세요!",
              "지금 이 순간이 골든타임입니다. 핵심 내용을 학습하세요 💪", "훌륭한 집중 상태예요! 빈칸추론이나 고난도 독해에 도전해보세요."],
    "relax": ["약간 이완된 상태예요. 중급 문제로 리듬을 유지해봐요.", "단어 암기나 개념 정리에 좋은 타이밍입니다.",
              "집중 전환 구간이에요. 잠깐 스트레칭 후 다시 시작해봐요.", "부담 없는 자료로 학습 리듬을 이어가세요."],
    "drowsy": ["집중도가 떨어졌어요. 5분 휴식 후 기초 문제부터 시작해요.", "졸음이 감지됩니다. 잠깐 일어나 환기해보세요 🌬️",
               "졸음 상태에서 푼 문제는 오답률이 높아요. 잠깐 쉬고 다시 시작해요!", "물 한 잔 마시고 오는 건 어때요?"],
    "unknown": ["헤드셋을 올바르게 착용했는지 확인해주세요.", "신호를 잡고 있어요. 잠시만 기다려주세요."],
}


class Simulator:
    """헤드셋 1개를 흉내 내는 신호 발생기.

    신호(집중지수 등)는 하나지만, 안정화 상태 · 코칭 메시지 · 세션 기록은 **사용자별**로 따로 관리한다.
    프레임은 Socket.IO room `user:<id>`(비로그인은 `anon`)에만 보낸다 — API_CONTRACT 12절과 같은 구조.
    """

    def __init__(self):
        self.mode = "auto"           # auto | focus | relax | drowsy | noise | off
        self.rng = random.Random()
        self.walker = Walker(self.rng)
        self.auto_state, self.auto_left = "relax", 20
        self.ctx = {}                # uid(None=비로그인) -> {cand, n, stable, msg_state, msg}
        self.base = self._blank()    # 세션 없는 화면용 프레임
        self.frames = {}             # uid -> 마지막 프레임

    def _blank(self):
        return {"connected": False, "poorSignalLevel": 200, "attention": 0, "meditation": 0,
                "eegPower": {k: 0 for k in BASE_POWER}, "ruleState": "unknown", "mlState": None,
                "stableState": "unknown", "coachingMessage": "EEG 장비 연결을 기다리는 중입니다.",
                "recommendation": "easy", "sessionId": None, "ts": time.time()}

    def frame_for(self, uid):
        return self.frames.get(uid) or self.base

    @property
    def frame(self):  # 하위 호환: 비로그인 기준 프레임
        return self.base

    def _stabilize(self, uid, raw):
        c = self.ctx.setdefault(uid, {"cand": None, "n": 0, "stable": "unknown", "msg_state": None,
                                      "msg": COACHING["unknown"][0]})
        if raw == c["cand"]:
            c["n"] += 1
        else:
            c["cand"], c["n"] = raw, 1
        if c["n"] >= 5:
            c["stable"] = raw
        stable = c["stable"] if c["stable"] != "unknown" or raw == "unknown" else raw
        if stable != c["msg_state"]:
            c["msg_state"] = stable
            c["msg"] = self.rng.choice(COACHING.get(stable, COACHING["unknown"]))
        return stable, c["msg"]

    def tick(self):
        now = time.time()
        if self.mode == "off":
            self.base = self._blank()
            self.frames = {}
            self.ctx.clear()
            return
        if self.mode == "auto":
            self.auto_left -= 1
            if self.auto_left <= 0:
                self.auto_state = self.rng.choices(STATES, weights=[0.45, 0.38, 0.17])[0]
                self.auto_left = self.rng.randint(15, 45)
            target = self.auto_state
        elif self.mode == "noise":
            target = self.rng.choice(STATES)
        else:
            target = self.mode
        att, med = self.walker.step(target)
        poor = self.rng.choice([51, 80, 200, 26]) if self.mode == "noise" else (0 if self.rng.random() > 0.03 else 26)
        if poor >= 200:
            att = med = 0
        rl = rule_state(att, poor)
        power = gen_power(target, self.rng) if poor < 200 else {k: 0 for k in BASE_POWER}

        def make(uid, act, ml):
            stable, msg = self._stabilize(uid, ml or rl)
            return {"connected": True, "poorSignalLevel": poor, "attention": att, "meditation": med,
                    "eegPower": power, "ruleState": rl, "mlState": ml, "stableState": stable,
                    "coachingMessage": msg, "recommendation": {"focus": "hard", "relax": "mid"}.get(stable, "easy"),
                    "sessionId": act["session_id"] if act else None, "ts": now}

        with LOCK:
            actives = {s["user_id"]: s for s in DB["sessions"].values() if not s.get("ended_at")}
            self.base = make(None, None, None)
            frames = {}
            for uid in set(actives) | set(CLIENTS.values()) - {None}:
                act = actives.get(uid)
                ml = None
                if DB["models"].get(uid, {}).get("active") and rl != "unknown":
                    ml = target if self.rng.random() < 0.85 else rl
                frames[uid] = make(uid, act, ml)
                if act:
                    DB["samples"].setdefault(act["session_id"], []).append({
                        "timestamp": now, "attention": att, "meditation": med, "poor_signal": poor,
                        "rule_label": rl, "ml_label": ml, **power,
                    })
            self.frames = frames

    def run(self):
        while True:
            try:
                self.tick()
                socketio.emit("eeg_data", self.base, to="anon")
                for uid in set(CLIENTS.values()) - {None}:
                    socketio.emit("eeg_data", self.frame_for(uid), to=f"user:{uid}")
            except Exception as e:  # pragma: no cover
                print("[SIM]", e)
            time.sleep(1.0)


CLIENTS = {}  # socket sid -> uid (비로그인 None)
SIM = Simulator()


# ════════════════════════════════════════════════════════════════════
#  Auth helpers
# ════════════════════════════════════════════════════════════════════
def current_uid():
    uid = session.get("user_id")
    return uid if uid in DB["users"] else None


def login_required(fn):
    @wraps(fn)
    def wrap(*a, **kw):
        if not current_uid():
            if request.path.startswith("/api/"):
                return err(401, "unauthorized", "로그인이 필요합니다")
            return redirect(url_for("login", next=request.full_path.rstrip("?")))
        return fn(*a, **kw)
    return wrap


def own_session_or_404(sid):
    s = DB["sessions"].get(sid)
    if not s or s["user_id"] != current_uid():
        abort(404)
    return s


@app.errorhandler(404)
def not_found(e):
    if request.path.startswith("/api/"):
        return err(404, "not_found", "요청한 항목을 찾을 수 없습니다")
    return render_template("error.html", code=404, message="페이지를 찾을 수 없습니다"), 404


# ════════════════════════════════════════════════════════════════════
#  Pages
# ════════════════════════════════════════════════════════════════════
@app.route("/")
def index():
    return render_template("index.html", logged_in=bool(current_uid()))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        if current_uid():
            return redirect(url_for("dashboard"))
        return render_template("login.html")
    body = request.get_json(silent=True) or {}
    u = next((u for u in DB["users"].values() if u["username"] == (body.get("username") or "").strip()), None)
    if not u or not check_password_hash(u["pw"], body.get("password") or ""):
        return err(401, "invalid_credentials", "아이디 또는 비밀번호가 틀렸습니다")
    session.clear()
    session["user_id"] = u["user_id"]
    session.permanent = bool(body.get("remember"))
    return jsonify({"ok": True, "user": {"user_id": u["user_id"], "username": u["username"]},
                    "redirect": "/dashboard" if u.get("onboarded") else "/welcome"})


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        if current_uid():
            return redirect(url_for("dashboard"))
        return render_template("register.html")
    body = request.get_json(silent=True) or {}
    name, pw = (body.get("username") or "").strip(), body.get("password") or ""
    if not re.fullmatch(r"[A-Za-z0-9_]{4,20}", name):
        return err(400, "invalid", "아이디는 영문·숫자·_ 4~20자입니다")
    if len(pw) < 8:
        return err(400, "invalid", "비밀번호는 8자 이상이어야 합니다")
    with LOCK:
        if any(u["username"].lower() == name.lower() for u in DB["users"].values()):
            return err(409, "duplicate", "이미 사용 중인 아이디입니다")
        uid = new_user(name, pw)
    # 가입 즉시 로그인 → 시작 가이드로
    session.clear()
    session["user_id"] = uid
    return jsonify({"ok": True, "redirect": "/welcome"}), 201


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


def page(name):
    @login_required
    def view():
        return render_template(f"{name}.html")
    view.__name__ = f"page_{name}"
    return view


app.add_url_rule("/dashboard", "dashboard", page("dashboard"))
app.add_url_rule("/session", "session_page", page("session"))
app.add_url_rule("/report", "report", page("report"))
app.add_url_rule("/grade", "grade", page("grade"))
app.add_url_rule("/wrongnote", "wrongnote", page("wrongnote"))
app.add_url_rule("/analysis", "analysis", page("analysis"))
app.add_url_rule("/coaching", "coaching", page("coaching"))
app.add_url_rule("/settings", "settings", page("settings"))
app.add_url_rule("/welcome", "welcome", page("welcome"))
app.add_url_rule("/materials", "materials", page("materials"))
app.add_url_rule("/history", "history", page("history"))


@app.route("/help")
def help_page():
    return render_template("help.html", logged_in=bool(current_uid()))


@app.after_request
def _persist_writes(resp):
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and resp.status_code < 400:
        mark_dirty()
    return resp


# ════════════════════════════════════════════════════════════════════
#  API — auth / system / eeg
# ════════════════════════════════════════════════════════════════════
@app.get("/api/auth/check")
def api_auth_check():
    name = (request.args.get("username") or "").strip().lower()
    return jsonify({"available": bool(name) and not any(u["username"].lower() == name for u in DB["users"].values())})


def user_public(u):
    return {"user_id": u["user_id"], "username": u["username"], "created_at": iso(u["created_at"]),
            "display_name": u.get("display_name") or "", "school": u.get("school") or "", "grade": u.get("grade"),
            "daily_goal_minutes": u.get("daily_goal_minutes", 60), "session_minutes": u.get("session_minutes", 30),
            "onboarded": bool(u.get("onboarded"))}


@app.get("/api/me")
@login_required
def api_me():
    return jsonify(user_public(DB["users"][current_uid()]))


@app.patch("/api/me")
@login_required
def api_me_patch():
    u, b = DB["users"][current_uid()], request.get_json(silent=True) or {}
    if "display_name" in b:
        name = (b.get("display_name") or "").strip()
        if len(name) > 20:
            return err(400, "invalid", "이름은 20자 이하로 입력하세요")
        u["display_name"] = name
    if "school" in b:
        u["school"] = (b.get("school") or "").strip()[:40]
    if "grade" in b:
        g = b.get("grade")
        if g not in (None, "", 1, 2, 3):
            return err(400, "invalid", "학년은 1~3 중에서 선택하세요")
        u["grade"] = g or None
    for key, lo, hi, label in (("daily_goal_minutes", 10, 600, "하루 목표"), ("session_minutes", 10, 120, "세션 길이")):
        if key in b:
            try:
                v = int(b[key])
            except (TypeError, ValueError):
                return err(400, "invalid", f"{label}는 숫자로 입력하세요")
            if not lo <= v <= hi:
                return err(400, "invalid", f"{label}는 {lo}~{hi}분 사이로 입력하세요")
            u[key] = v
    if "onboarded" in b:
        u["onboarded"] = bool(b["onboarded"])
    return jsonify({"ok": True, "user": user_public(u)})


@app.delete("/api/me")
@login_required
def api_me_delete():
    uid, b = current_uid(), request.get_json(silent=True) or {}
    if not check_password_hash(DB["users"][uid]["pw"], b.get("password") or ""):
        return err(403, "wrong_password", "비밀번호가 틀렸습니다")
    with LOCK:
        sids = [sid for sid, s in DB["sessions"].items() if s["user_id"] == uid]
        for sid in sids:
            DB["sessions"].pop(sid, None)
            DB["samples"].pop(sid, None)
            SUMMARY_CACHE.pop(sid, None)
        for wid in [w for w, x in DB["wrongnotes"].items() if x["user_id"] == uid]:
            DB["wrongnotes"].pop(wid, None)
        DB["models"].pop(uid, None)
        DB["tokens"].pop(uid, None)
        DB["users"].pop(uid, None)
    session.clear()
    return jsonify({"ok": True})


@app.get("/api/export/sessions.csv")
@login_required
def api_export():
    buf = io.StringIO()
    buf.write("\ufeff")  # 엑셀 한글 깨짐 방지
    w = csv.writer(buf)
    w.writerow(["세션ID", "시작", "종료", "학습시간(분)", "카테고리", "자료", "자가평가", "맞은개수", "전체문항", "오답률(%)",
                "평균집중지수", "집중비율(%)", "이완비율(%)", "졸음비율(%)", "유효샘플", "메모"])
    rating = {"good": "집중됨", "soso": "보통", "bad": "집중 안 됨"}
    for s in reversed(user_sessions(current_uid())):
        it = session_item(s)
        sc, e, m = it["score"], it["eeg"], it["material"]
        w.writerow([s["session_id"], it["started_at"], it["ended_at"], round(it["duration_seconds"] / 60, 1),
                    m["category"] if m else "", m["title"] if m else "자유 학습", rating.get(s.get("self_rating"), ""),
                    sc["correct_count"] if sc else "", sc["total_count"] if sc else "", sc["wrong_rate"] if sc else "",
                    e["avg_attention"] if e["avg_attention"] is not None else "", e["focus_ratio"], e["relax_ratio"], e["drowsy_ratio"],
                    e["valid_samples"], s.get("notes") or ""])
    fname = f"brainlearn_sessions_{date.today().isoformat()}.csv"
    return Response(buf.getvalue().encode("utf-8"), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={fname}"})


@app.post("/api/me/password")
@login_required
def api_me_password():
    body = request.get_json(silent=True) or {}
    u = DB["users"][current_uid()]
    if not check_password_hash(u["pw"], body.get("current_password") or ""):
        return err(403, "wrong_password", "현재 비밀번호가 틀렸습니다")
    if len(body.get("new_password") or "") < 8:
        return err(400, "invalid", "새 비밀번호는 8자 이상이어야 합니다")
    u["pw"] = generate_password_hash(body["new_password"])
    return jsonify({"ok": True})


@app.get("/api/system")
def api_system():
    f = SIM.frame_for(current_uid())
    return jsonify({"mode": "mock", "version": "1.0.0-mock",
                    "eeg": {"connected": f["connected"], "source": "simulator", "poor_signal": f["poorSignalLevel"]},
                    "simulator": {"available": True, "mode": SIM.mode}})


@app.post("/api/dev/eeg")
def api_dev_eeg():
    mode = (request.get_json(silent=True) or {}).get("mode")
    if mode not in ("auto", "focus", "relax", "drowsy", "noise", "off"):
        return err(400, "invalid", "mode는 auto/focus/relax/drowsy/noise/off 중 하나")
    SIM.mode = mode
    SIM.auto_left = 0
    return jsonify({"ok": True, "mode": mode})


@app.post("/api/dev/seed")
@login_required
def api_dev_seed():
    uid = current_uid()
    if any(s["user_id"] == uid for s in DB["sessions"].values()):
        return err(409, "not_empty", "이미 학습 기록이 있는 계정에는 넣을 수 없어요. 새 계정에서 시도하세요")
    with LOCK:
        seed_demo(uid)
        DB["users"][uid]["onboarded"] = True
    return jsonify({"ok": True, "sessions": len(user_sessions(uid))})


@app.post("/api/dev/reset")
def api_dev_reset():
    reset_db()
    session.clear()
    return jsonify({"ok": True})


@app.get("/api/eeg")
def api_eeg():
    return jsonify(SIM.frame_for(current_uid()))


# ════════════════════════════════════════════════════════════════════
#  API — EEG 브리지 기기 토큰 (계약서 §12). 목 서버는 발급·조회·무효화만 지원하고 eeg_push 는 받지 않는다.
# ════════════════════════════════════════════════════════════════════
def device_status(uid):
    t = DB["tokens"].get(uid)
    return {"issued": bool(t), "created_at": iso(t["created_at"]) if t else None,
            "last_seen": iso(t["last_seen"]) if t and t.get("last_seen") else None, "connected": False}


@app.get("/api/device/token")
@login_required
def api_device_status():
    return jsonify(device_status(current_uid()))


@app.post("/api/device/token")
@login_required
def api_device_issue():
    import hashlib
    import secrets
    uid = current_uid()
    token = "bl_" + secrets.token_urlsafe(32)
    DB["tokens"][uid] = {"token_hash": hashlib.sha256(token.encode()).hexdigest(), "created_at": datetime.now(), "last_seen": None}
    return jsonify({"ok": True, "token": token, **device_status(uid)}), 201


@app.delete("/api/device/token")
@login_required
def api_device_revoke():
    DB["tokens"].pop(current_uid(), None)
    return jsonify({"ok": True})


# ════════════════════════════════════════════════════════════════════
#  API — materials
# ════════════════════════════════════════════════════════════════════
@app.get("/api/materials")
@login_required
def api_materials():
    cat, q = request.args.get("category"), (request.args.get("q") or "").strip().lower()
    items = [m for m in DB["materials"].values() if (not cat or m["category"] == cat) and (not q or q in m["title"].lower())]
    items.sort(key=lambda m: (CATEGORY_ORDER.index(m["category"]) if m["category"] in CATEGORY_ORDER else 99, m["title"]))
    cats = Counter(m["category"] for m in DB["materials"].values())
    stats = material_stats(current_uid())
    return jsonify({
        "items": [{**material_public(m), "stats": stats.get(m["material_id"], EMPTY_MSTAT)} for m in items],
        "categories": [{"name": c, "count": cats[c], "difficulty": classify_material(c)[1]} for c in CATEGORY_ORDER if cats.get(c)],
    })


EMPTY_MSTAT = {"sessions": 0, "minutes": 0.0, "last_studied_at": None, "avg_attention": None,
               "last_score": None, "best_wrong_rate": None, "wrong_open": 0}


def material_stats(uid):
    """자료별 내 학습 통계"""
    out = {}
    for s in reversed(user_sessions(uid)):  # 오래된 순 → 마지막이 최신
        mid = s.get("material_id")
        if not mid:
            continue
        st = out.setdefault(mid, {**EMPTY_MSTAT, "_att": []})
        st["sessions"] += 1
        st["minutes"] = r1(st["minutes"] + (s["ended_at"] - s["started_at"]).total_seconds() / 60)
        st["last_studied_at"] = iso(s["started_at"])
        a = eeg_summary(s["session_id"])["avg_attention"]
        if a is not None:
            st["_att"].append(a)
        sc = make_score(s.get("correct_count"), s.get("total_count"))
        if sc:
            st["last_score"] = sc
            if st["best_wrong_rate"] is None or sc["wrong_rate"] < st["best_wrong_rate"]:
                st["best_wrong_rate"] = sc["wrong_rate"]
    for w in DB["wrongnotes"].values():
        if w["user_id"] == uid and not w["is_resolved"] and w["material_id"]:
            out.setdefault(w["material_id"], {**EMPTY_MSTAT, "_att": []})["wrong_open"] += 1
    for st in out.values():
        att = st.pop("_att")
        st["avg_attention"] = r1(statistics.fmean(att)) if att else None
    return out


@app.get("/api/materials/<int:mid>")
@login_required
def api_material(mid):
    m = DB["materials"].get(mid)
    if not m:
        abort(404)
    return jsonify(material_public(m))


@app.get("/materials/file/<int:mid>")
@login_required
def material_file(mid):
    m = DB["materials"].get(mid)
    if not m:
        abort(404)
    if m["_path"] and os.path.exists(m["_path"]):
        return send_file(m["_path"], mimetype="application/pdf" if m["file_type"] == "pdf" else None)
    return Response(placeholder_pdf(mid), mimetype="application/pdf")


@app.get("/api/materials/recommend")
@login_required
def api_recommend():
    uid, limit = current_uid(), request.args.get("limit", 5, type=int)
    sessions = user_sessions(uid)
    act = active_session(uid)
    frame = SIM.frame_for(uid)
    if act and frame["connected"] and frame["stableState"] != "unknown":
        basis, state = "live", frame["stableState"]
        level = {"focus": "hard", "relax": "mid"}.get(state, "easy")
        reason = {"focus": "집중 상태 최고조 — 고난도 도전 타이밍", "relax": "이완 상태 — 중급으로 리듬 유지",
                  "drowsy": "졸음 감지 — 기초부터 가볍게"}[state]
    elif sessions:
        last = sessions[0]
        e = eeg_summary(last["session_id"])
        basis, state = "history", e["dominant_state"]
        sc = make_score(last.get("correct_count"), last.get("total_count"))
        if last.get("self_rating") == "good" and (sc is None or sc["wrong_rate"] <= 20):
            level, reason = "hard", "직전 세션 집중도 우수 — 한 단계 위로 도전"
        elif last.get("self_rating") == "bad" or (sc and sc["wrong_rate"] >= 40):
            level, reason = "easy", "직전 세션이 어려웠어요 — 기초부터 다시"
        else:
            level, reason = "mid", "직전 세션 보통 — 중급으로 꾸준히"
    else:
        basis, state, level, reason = "first", "unknown", "easy", "첫 학습 — 기초 자료부터 시작해요"

    diffs = {"easy": [1], "mid": [2, 3], "hard": [3, 4]}[level]
    recent = {s.get("material_id") for s in sessions[:5]}
    open_wrong = Counter(w["material_id"] for w in DB["wrongnotes"].values()
                         if w["user_id"] == uid and not w["is_resolved"] and w["material_id"])
    items, used = [], set()
    for mid, n in open_wrong.most_common(2):
        m = DB["materials"].get(mid)
        if m:
            items.append({**material_public(m), "reason": f"오답노트 {n}문항 복습 필요", "tag": "wrong"})
            used.add(mid)
    pool = [m for m in DB["materials"].values() if m["difficulty"] in diffs and m["material_id"] not in used]
    rng = random.Random(f"{uid}-{level}-{date.today()}")
    rng.shuffle(pool)
    pool.sort(key=lambda m: m["material_id"] in recent)
    for m in pool:
        if len(items) >= limit:
            break
        tag = "review" if m["material_id"] in recent else "state"
        items.append({**material_public(m), "reason": "최근 학습한 자료 — 복습" if tag == "review" else reason, "tag": tag})
        used.add(m["material_id"])
    return jsonify({"basis": basis, "state": state, "level": level, "reason": reason, "items": items[:limit]})


# ════════════════════════════════════════════════════════════════════
#  API — sessions
# ════════════════════════════════════════════════════════════════════
def parse_score(body, required=False):
    c, t = body.get("correct_count"), body.get("total_count")
    if c in ("", None) and t in ("", None):
        if required:
            return None, err(400, "invalid_score", "맞은 개수와 전체 문항 수를 입력하세요")
        return (None, None), None
    try:
        if any(isinstance(v, bool) or (isinstance(v, float) and not v.is_integer()) for v in (c, t)):
            raise ValueError
        c, t = int(c), int(t)
    except (TypeError, ValueError):
        return None, err(400, "invalid_score", "맞은 개수와 전체 문항 수는 정수여야 합니다")
    if not (1 <= t <= 500):
        return None, err(400, "invalid_score", "전체 문항 수는 1~500 사이여야 합니다")
    if not (0 <= c <= t):
        return None, err(400, "invalid_score", "맞은 개수는 0 이상, 전체 문항 수 이하여야 합니다")
    return (c, t), None


@app.post("/api/session/start")
@login_required
def api_session_start():
    uid = current_uid()
    body = request.get_json(silent=True) or {}
    with LOCK:
        act = active_session(uid)
        if act:
            return err(409, "already_active", "진행 중인 세션이 있습니다", session_id=act["session_id"])
        mid = body.get("material_id")
        if mid is not None and mid not in DB["materials"]:
            return err(400, "invalid", "존재하지 않는 자료입니다")
        sid = next_id("session")
        now = datetime.now()
        DB["sessions"][sid] = {"session_id": sid, "user_id": uid, "material_id": mid, "started_at": now,
                               "ended_at": None, "self_rating": None, "notes": "", "correct_count": None, "total_count": None}
        DB["samples"][sid] = []
    return jsonify({"session_id": sid, "started_at": iso(now)})


@app.get("/api/session/active")
@login_required
def api_session_active():
    act = active_session(current_uid())
    if not act:
        return jsonify({"active": False})
    return jsonify({"active": True, "session_id": act["session_id"], "material_id": act["material_id"],
                    "started_at": iso(act["started_at"]),
                    "elapsed_seconds": int((datetime.now() - act["started_at"]).total_seconds())})


@app.post("/api/session/end")
@login_required
def api_session_end():
    uid = current_uid()
    body = request.get_json(silent=True) or {}
    rating = body.get("self_rating")
    if rating not in ("good", "soso", "bad"):
        return err(400, "invalid_rating", "자가평가를 선택하세요")
    sc, e = parse_score(body)
    if e:
        return e
    notes = (body.get("notes") or "")[:500]
    with LOCK:
        act = active_session(uid)
        if not act:
            return err(400, "no_active_session", "진행 중인 세션이 없습니다")
        act.update({"ended_at": datetime.now(), "self_rating": rating, "notes": notes,
                    "correct_count": sc[0], "total_count": sc[1]})
        SUMMARY_CACHE.pop(act["session_id"], None)
        summ = eeg_summary(act["session_id"])
        status = model_status(uid)
        queued = status["progress"]["ready"]
        if queued:
            train_model(uid)
    return jsonify({"ok": True, "session_id": act["session_id"], "score": make_score(*sc),
                    "labeled_samples": summ["valid_samples"], "model": {"retrain_queued": queued}})


@app.post("/api/session/cancel")
@login_required
def api_session_cancel():
    with LOCK:
        act = active_session(current_uid())
        if not act:
            return err(400, "no_active_session", "진행 중인 세션이 없습니다")
        DB["sessions"].pop(act["session_id"], None)
        DB["samples"].pop(act["session_id"], None)
    return jsonify({"ok": True})


@app.get("/api/sessions")
@login_required
def api_sessions():
    limit = max(1, min(100, request.args.get("limit", 20, type=int)))
    offset = max(0, request.args.get("offset", 0, type=int))
    items = user_sessions(current_uid())
    a = request.args
    if a.get("days", type=int):
        cut = datetime.now() - timedelta(days=a.get("days", type=int))
        items = [s for s in items if s["started_at"] >= cut]
    if a.get("category"):
        cat = a.get("category")
        items = [s for s in items if ((DB["materials"].get(s.get("material_id")) or {}).get("category") or "자유 학습") == cat]
    if a.get("material_id", type=int):
        items = [s for s in items if s.get("material_id") == a.get("material_id", type=int)]
    if a.get("rating") in ("good", "soso", "bad"):
        items = [s for s in items if s.get("self_rating") == a.get("rating")]
    if a.get("scored") in ("1", "0"):
        want = a.get("scored") == "1"
        items = [s for s in items if bool(s.get("total_count")) == want]
    return jsonify({"items": [session_item(s) for s in items[offset:offset + limit]], "total": len(items)})


@app.get("/api/session/<int:sid>")
@login_required
def api_session_detail(sid):
    s = own_session_or_404(sid)
    return jsonify(session_item(s, detail=True))


@app.get("/api/session/<int:sid>/samples")
@login_required
def api_session_samples(sid):
    s = own_session_or_404(sid)
    mx = max(10, min(5000, request.args.get("max", 600, type=int)))
    raw = DB["samples"].get(sid, [])
    t0 = s["started_at"].timestamp()

    def pack(chunk):
        valid = [x for x in chunk if x["poor_signal"] < 50 and x["attention"] > 0]
        base = chunk[len(chunk) // 2]
        if valid:
            st = Counter(sample_state(x) for x in valid).most_common(1)[0][0]
            att = round(statistics.fmean(x["attention"] for x in valid))
            med = round(statistics.fmean(x["meditation"] for x in valid))
        else:
            st, att, med = "unknown", 0, 0
        return {"t": int(base["timestamp"] - t0), "timestamp": base["timestamp"], "attention": att, "meditation": med,
                "poor_signal": base["poor_signal"] if not valid else 0, "state": st,
                "rule_label": base["rule_label"], "ml_label": base.get("ml_label")}

    if len(raw) <= mx:
        items = [pack([x]) for x in raw]
        down = False
    else:
        step = len(raw) / mx
        items = [pack(raw[int(i * step):max(int(i * step) + 1, int((i + 1) * step))]) for i in range(mx)]
        down = True
    return jsonify({"items": items, "downsampled": down})


@app.put("/api/session/<int:sid>/score")
@login_required
def api_session_score(sid):
    s = own_session_or_404(sid)
    sc, e = parse_score(request.get_json(silent=True) or {}, required=True)
    if e:
        return e
    s["correct_count"], s["total_count"] = sc
    return jsonify({"ok": True, "score": make_score(*sc)})


@app.delete("/api/session/<int:sid>/score")
@login_required
def api_session_score_delete(sid):
    s = own_session_or_404(sid)
    s["correct_count"] = s["total_count"] = None
    return jsonify({"ok": True})


@app.delete("/api/session/<int:sid>")
@login_required
def api_session_delete(sid):
    own_session_or_404(sid)
    with LOCK:
        DB["sessions"].pop(sid, None)
        DB["samples"].pop(sid, None)
        SUMMARY_CACHE.pop(sid, None)
        for w in DB["wrongnotes"].values():
            if w["session_id"] == sid:
                w["session_id"] = None
    return jsonify({"ok": True})


# ════════════════════════════════════════════════════════════════════
#  API — grades
# ════════════════════════════════════════════════════════════════════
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


@app.get("/api/grades")
@login_required
def api_grades():
    days = request.args.get("days", 0, type=int)
    sessions = [s for s in user_sessions(current_uid()) if s.get("total_count")]
    if days:
        cut = datetime.now() - timedelta(days=days)
        sessions = [s for s in sessions if s["started_at"] >= cut]
    chrono = list(reversed(sessions))
    history = []
    for s in chrono:
        e = eeg_summary(s["session_id"])
        m = DB["materials"].get(s["material_id"])
        sc = make_score(s["correct_count"], s["total_count"])
        history.append({"session_id": s["session_id"], "started_at": iso(s["started_at"]),
                        "material_title": m["title"] if m else "자유 학습", "category": m["category"] if m else "자유 학습",
                        "correct_count": sc["correct_count"], "total_count": sc["total_count"], "wrong_rate": sc["wrong_rate"],
                        "avg_attention": e["avg_attention"], "focus_ratio": e["focus_ratio"],
                        "self_rating": s.get("self_rating"), "dominant_state": e["dominant_state"]})

    by_cat = defaultdict(list)
    for s in sessions:
        m = DB["materials"].get(s["material_id"])
        by_cat[m["category"] if m else "자유 학습"].append(s)
    cats = []
    for c in sorted(by_cat, key=lambda c: CATEGORY_ORDER.index(c) if c in CATEGORY_ORDER else 99):
        arr = by_cat[c]
        atts = [eeg_summary(s["session_id"])["avg_attention"] for s in arr]
        atts = [a for a in atts if a is not None]
        cats.append({"category": c, "sessions": len(arr), "total_questions": sum(s["total_count"] for s in arr),
                     "correct": sum(s["correct_count"] for s in arr), "wrong_rate": weighted_wrong(arr),
                     "avg_attention": r1(statistics.fmean(atts)) if atts else None})

    def group(keyfn, keys):
        out = {}
        for k in keys:
            arr = [s for s in sessions if keyfn(s) == k]
            out[k] = {"sessions": len(arr), "wrong_rate": weighted_wrong(arr)} if arr else None
        return out

    eligible = [c for c in cats if c["sessions"] >= 2]
    recent, prev = chrono[-5:], chrono[-10:-5]
    xs = [h["avg_attention"] for h in history if h["avg_attention"] is not None]
    ys = [h["wrong_rate"] for h in history if h["avg_attention"] is not None]
    return jsonify({
        "summary": {
            "scored_sessions": len(sessions),
            "total_questions": sum(s["total_count"] for s in sessions),
            "total_correct": sum(s["correct_count"] for s in sessions),
            "avg_wrong_rate": weighted_wrong(sessions),
            "recent_wrong_rate": weighted_wrong(recent),
            "prev_wrong_rate": weighted_wrong(prev) if prev else None,
            "best_category": min(eligible, key=lambda c: c["wrong_rate"])["category"] if eligible else None,
            "worst_category": max(eligible, key=lambda c: c["wrong_rate"])["category"] if eligible else None,
        },
        "history": history, "by_category": cats,
        "by_rating": group(lambda s: s.get("self_rating"), ("good", "soso", "bad")),
        "by_state": group(lambda s: eeg_summary(s["session_id"])["dominant_state"], STATES),
        "correlation": pearson(xs, ys),
    })


# ════════════════════════════════════════════════════════════════════
#  API — wrongnote
# ════════════════════════════════════════════════════════════════════
def wrong_public(w):
    m = DB["materials"].get(w["material_id"])
    return {"wrongnote_id": w["wrongnote_id"], "material": material_public(m, brief=True) if m else None,
            "session_id": w["session_id"], "question_num": w["question_num"], "eeg_state": w["eeg_state"],
            "attention": w["attention"], "note": w["note"], "is_resolved": w["is_resolved"],
            "created_at": iso(w["created_at"]), "resolved_at": iso(w["resolved_at"])}


def own_wrong_or_404(wid):
    w = DB["wrongnotes"].get(wid)
    if not w or w["user_id"] != current_uid():
        abort(404)
    return w


@app.get("/api/wrongnote")
@login_required
def api_wrongnote():
    status = request.args.get("status", "open")
    mine = [w for w in DB["wrongnotes"].values() if w["user_id"] == current_uid()]
    sel = [w for w in mine if status == "all" or (status == "resolved") == w["is_resolved"]]
    sel.sort(key=lambda w: w["created_at"], reverse=True)
    opens = [w for w in mine if not w["is_resolved"]]
    return jsonify({"items": [wrong_public(w) for w in sel],
                    "counts": {"open": len(opens), "resolved": len(mine) - len(opens),
                               "by_state": {k: sum(1 for w in opens if w["eeg_state"] == k) for k in (*STATES, "unknown")}}})


@app.post("/api/wrongnote")
@login_required
def api_wrongnote_add():
    uid, b = current_uid(), request.get_json(silent=True) or {}
    mid, sid = b.get("material_id"), b.get("session_id")
    if mid is not None and mid not in DB["materials"]:
        return err(400, "invalid", "존재하지 않는 자료입니다")
    if sid is not None:
        s = DB["sessions"].get(sid)
        if not s or s["user_id"] != uid:
            return err(400, "invalid", "존재하지 않는 세션입니다")
    nums = b.get("question_nums")
    if nums is None and b.get("question_num") is not None:
        nums = [b.get("question_num")]
    try:
        nums = sorted({int(n) for n in (nums or []) if 1 <= int(n) <= 500})
    except (TypeError, ValueError):
        return err(400, "invalid", "문항 번호는 1~500 사이 숫자여야 합니다")
    state = b.get("eeg_state") if b.get("eeg_state") in (*STATES, "unknown") else "unknown"
    try:
        attention = max(0, min(100, int(b.get("attention") or 0)))
    except (TypeError, ValueError):
        return err(400, "invalid", "집중지수는 0~100 사이 숫자여야 합니다")
    created = []
    with LOCK:
        for q in nums or [None]:
            wid = next_id("wrongnote")
            DB["wrongnotes"][wid] = {"wrongnote_id": wid, "user_id": uid, "material_id": mid, "session_id": sid,
                                     "question_num": q, "eeg_state": state, "attention": attention,
                                     "note": (b.get("note") or "")[:300], "is_resolved": False,
                                     "created_at": datetime.now(), "resolved_at": None}
            created.append(wid)
    return jsonify({"ok": True, "created": created}), 201


@app.patch("/api/wrongnote/<int:wid>")
@login_required
def api_wrongnote_patch(wid):
    w, b = own_wrong_or_404(wid), request.get_json(silent=True) or {}
    if "is_resolved" in b:
        w["is_resolved"] = bool(b["is_resolved"])
        w["resolved_at"] = datetime.now() if w["is_resolved"] else None
    if "note" in b:
        w["note"] = (b["note"] or "")[:300]
    return jsonify({"ok": True, "item": wrong_public(w)})


@app.delete("/api/wrongnote/<int:wid>")
@login_required
def api_wrongnote_delete(wid):
    own_wrong_or_404(wid)
    DB["wrongnotes"].pop(wid, None)
    return jsonify({"ok": True})


# ════════════════════════════════════════════════════════════════════
#  API — analysis / dashboard / model / coaching
# ════════════════════════════════════════════════════════════════════
def daily_rows(uid, days):
    today = date.today()
    sessions = user_sessions(uid)
    rows = []
    for i in range(days - 1, -1, -1):
        d = today - timedelta(days=i)
        arr = [s for s in sessions if s["started_at"].date() == d]
        atts = [(eeg_summary(s["session_id"])["avg_attention"], eeg_summary(s["session_id"])["valid_samples"]) for s in arr]
        atts = [(a, n) for a, n in atts if a is not None and n]
        rows.append({
            "date": d.isoformat(), "weekday": WEEKDAY_KO[d.weekday()], "sessions": len(arr),
            "minutes": r1(sum((s["ended_at"] - s["started_at"]).total_seconds() for s in arr) / 60) if arr else 0.0,
            "avg_attention": r1(sum(a * n for a, n in atts) / sum(n for _, n in atts)) if atts else None,
            "wrong_rate": weighted_wrong([s for s in arr if s.get("total_count")]),
        })
    return rows


@app.get("/api/analysis/overview")
@login_required
def api_analysis():
    uid = current_uid()
    days = request.args.get("days", 7, type=int)
    days = days if days in (7, 30, 90) else 7
    cut = datetime.combine(date.today() - timedelta(days=days - 1), datetime.min.time())
    sessions = [s for s in user_sessions(uid) if s["started_at"] >= cut]
    hourly = defaultdict(lambda: [0.0, 0])
    tot_n = 0
    st_counts = Counter()
    att_sum = 0.0
    for s in sessions:
        e = eeg_summary(s["session_id"])
        for h, (a, n) in e["_hourly"].items():
            hourly[h][0] += a
            hourly[h][1] += n
        for st in STATES:
            st_counts[st] += e["by_state"][st]["count"]
        if e["avg_attention"] is not None:
            att_sum += e["avg_attention"] * e["valid_samples"]
            tot_n += e["valid_samples"]
    vsum = sum(st_counts.values()) or 1
    cats = defaultdict(list)
    for s in sessions:
        m = DB["materials"].get(s["material_id"])
        cats[m["category"] if m else "자유 학습"].append(s)
    cat_rows = []
    for c, arr in sorted(cats.items(), key=lambda kv: -len(kv[1])):
        es = [eeg_summary(s["session_id"]) for s in arr]
        n = sum(e["valid_samples"] for e in es)
        cat_rows.append({"category": c, "sessions": len(arr),
                         "minutes": r1(sum((s["ended_at"] - s["started_at"]).total_seconds() for s in arr) / 60),
                         "avg_attention": r1(sum((e["avg_attention"] or 0) * e["valid_samples"] for e in es) / n) if n else None,
                         "wrong_rate": weighted_wrong([s for s in arr if s.get("total_count")])})
    return jsonify({
        "range": {"from": cut.date().isoformat(), "to": date.today().isoformat(), "days": days},
        "kpi": {"sessions": len(sessions),
                "minutes": r1(sum((s["ended_at"] - s["started_at"]).total_seconds() for s in sessions) / 60),
                "avg_attention": r1(att_sum / tot_n) if tot_n else None,
                "focus_ratio": r1(st_counts["focus"] / vsum * 100) if st_counts else None,
                "avg_wrong_rate": weighted_wrong([s for s in sessions if s.get("total_count")])},
        "daily": daily_rows(uid, days),
        "hourly": [{"hour": h, "avg_attention": r1(hourly[h][0] / hourly[h][1]) if hourly[h][1] else None,
                    "samples": hourly[h][1]} for h in range(24)],
        "states": {st: r1(st_counts[st] / vsum * 100) for st in STATES},
        "categories": cat_rows,
    })


def streak(uid):
    days = {s["started_at"].date() for s in user_sessions(uid)}
    d, n = date.today(), 0
    if d not in days:
        d -= timedelta(days=1)
    while d in days:
        n += 1
        d -= timedelta(days=1)
    return n


@app.get("/api/dashboard")
@login_required
def api_dashboard():
    uid = current_uid()
    sessions = user_sessions(uid)
    today = date.today()
    es = [eeg_summary(s["session_id"]) for s in sessions]
    n = sum(e["valid_samples"] for e in es)
    scored = [s for s in sessions if s.get("total_count")]
    today_sess = [s for s in sessions if s["started_at"].date() == today]
    tl = None
    if today_sess:
        t = today_sess[0]
        raw = [x for x in DB["samples"].get(t["session_id"], [])]
        step = max(1, len(raw) // 120)
        t0 = t["started_at"].timestamp()
        tl = {"session_id": t["session_id"], "samples": [
            {"t": int(raw[i]["timestamp"] - t0),
             "attention": round(statistics.fmean(x["attention"] for x in raw[i:i + step])),
             "state": Counter(sample_state(x) for x in raw[i:i + step]).most_common(1)[0][0]}
            for i in range(0, len(raw), step)][:120]}
    return jsonify({
        "stats": {
            "total_sessions": len(sessions),
            "total_minutes": r1(sum((s["ended_at"] - s["started_at"]).total_seconds() for s in sessions) / 60),
            "today_minutes": r1(sum((s["ended_at"] - s["started_at"]).total_seconds() for s in today_sess) / 60),
            "avg_attention": r1(sum((e["avg_attention"] or 0) * e["valid_samples"] for e in es) / n) if n else None,
            "streak_days": streak(uid),
            "avg_wrong_rate": weighted_wrong(scored), "scored_sessions": len(scored),
            "wrongnote_open": sum(1 for w in DB["wrongnotes"].values() if w["user_id"] == uid and not w["is_resolved"]),
            "daily_goal_minutes": DB["users"][uid].get("daily_goal_minutes", 60),
            "today_sessions": len(today_sess),
        },
        "today": tl,
        "recent": [session_item(s) for s in sessions[:5]],
        "weekly": daily_rows(uid, 7),
        "model": model_status(uid),
    })


@app.get("/api/model")
@login_required
def api_model():
    return jsonify(model_status(current_uid()))


@app.post("/api/model/retrain")
@login_required
def api_model_retrain():
    uid = current_uid()
    st = model_status(uid)
    if not st["progress"]["ready"]:
        return err(400, "not_ready", st["progress"]["message"])
    if st["training"]:
        return err(409, "busy", "이미 학습 중입니다")
    train_model(uid)
    return jsonify({"ok": True}), 202


@app.get("/api/coaching")
@login_required
def api_coaching():
    uid = current_uid()
    sessions = user_sessions(uid)
    scored = [s for s in sessions if s.get("total_count")]
    chrono = list(reversed(scored))
    recent, prev = weighted_wrong(chrono[-5:]), weighted_wrong(chrono[-10:-5]) if len(chrono) > 5 else None
    es = [eeg_summary(s["session_id"]) for s in sessions]
    n = sum(e["valid_samples"] for e in es)
    avg_att = r1(sum((e["avg_attention"] or 0) * e["valid_samples"] for e in es) / n) if n else None
    hourly = defaultdict(lambda: [0.0, 0])
    for e in es:
        for h, (a, c) in e["_hourly"].items():
            hourly[h][0] += a
            hourly[h][1] += c
    best_hour = max((h for h in hourly if hourly[h][1] >= 300), key=lambda h: hourly[h][0] / hourly[h][1], default=None)
    open_wrong = [w for w in DB["wrongnotes"].values() if w["user_id"] == uid and not w["is_resolved"]]
    drowsy_wrong = sum(1 for w in open_wrong if w["eeg_state"] == "drowsy")
    long_good = [ (s["ended_at"] - s["started_at"]).total_seconds() / 60 for s in sessions if s.get("self_rating") == "good"]
    rec_min = int(round(statistics.median(long_good) / 5) * 5) if len(long_good) >= 3 else DB["users"][uid].get("session_minutes", 30)
    today_done = any(s["started_at"].date() == date.today() for s in sessions)

    if not sessions:
        tone, head, msg = "first", "첫 학습을 시작해볼까요?", "헤드셋을 착용하고 첫 세션을 완료하면, 뇌파 데이터가 쌓일수록 코칭이 정확해집니다."
    elif recent is not None and prev is not None and prev - recent >= 3:
        tone, head = "positive", f"최근 오답률이 {r1(prev - recent)}%p 줄었어요"
        msg = f"최근 5회 평균 오답률 {recent}%로 이전 5회({prev}%)보다 좋아졌습니다. 지금 학습 패턴을 유지하세요."
    elif recent is not None and prev is not None and recent - prev >= 3:
        tone, head = "caution", f"최근 오답률이 {r1(recent - prev)}%p 올랐어요"
        msg = f"최근 5회 평균 오답률 {recent}% — 세션 길이를 줄이고 집중도가 높은 시간대에 문제 풀이를 배치해보세요."
    else:
        tone, head = "neutral", "꾸준히 잘하고 있어요"
        parts = [f"평균 집중도 {avg_att}" if avg_att is not None else None,
                 f"최근 오답률 {recent}%" if recent is not None else None]
        parts = [x for x in parts if x]
        msg = (", ".join(parts) + "로 안정적인 흐름입니다.") if parts else "세션을 마칠 때 맞은 개수를 입력하면 오답률 코칭이 시작돼요."

    tips = []
    if best_hour is not None:
        tips.append({"type": "info", "icon": "clock", "title": f"{best_hour}시대에 집중이 가장 잘 돼요",
                     "desc": f"{best_hour}시대 평균 집중도가 가장 높습니다. 고난도 자료를 이 시간에 배치하세요."})
    if drowsy_wrong >= 2:
        tips.append({"type": "caution", "icon": "coffee", "title": f"졸음 상태 오답 {drowsy_wrong}문항",
                     "desc": "졸린 상태에서 틀린 문제는 컨디션이 좋을 때 다시 풀면 맞힐 가능성이 높아요."})
    tips.append({"type": "positive", "icon": "clock", "title": f"권장 세션 길이 {rec_min}분",
                 "desc": "'집중 잘 됐어요'로 평가한 세션들의 중간 길이입니다."})
    if streak(uid) >= 3:
        tips.append({"type": "positive", "icon": "flame", "title": f"{streak(uid)}일 연속 학습 중",
                     "desc": "꾸준함이 집중력 향상의 가장 큰 변수예요."})

    plan = []
    if open_wrong:
        plan.append({"title": f"오답노트 {len(open_wrong)}문항 중 3문항 복습", "desc": "졸음 상태 오답부터 다시 풀어보세요.",
                     "done": False, "action": {"label": "오답노트 열기", "href": "/wrongnote"}})
    plan.append({"title": f"{rec_min}분 학습 세션 1회", "desc": "추천 자료로 세션을 시작하고 끝나면 맞은 개수를 입력하세요.",
                 "done": today_done, "action": {"label": "학습 시작", "href": "/session"}})
    plan.append({"title": "세션 리포트 확인", "desc": "집중 골든타임과 오답률을 확인하고 다음 전략을 정하세요.",
                 "done": False, "action": {"label": "리포트 보기", "href": "/report"}})
    for i, p in enumerate(plan, 1):
        p["step"] = i
    return jsonify({"tone": tone, "headline": head, "message": msg, "best_hour": best_hour,
                    "recommended_minutes": rec_min, "tips": tips[:4], "plan": plan})


# ════════════════════════════════════════════════════════════════════
@socketio.on("connect")
def on_connect():
    uid = current_uid()
    CLIENTS[request.sid] = uid
    join_room(f"user:{uid}" if uid else "anon")
    socketio.emit("eeg_data", SIM.frame_for(uid), to=request.sid)


@socketio.on("disconnect")
def on_disconnect(*_):
    CLIENTS.pop(request.sid, None)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="BrainLearn mock server")
    ap.add_argument("--demo", action="store_true", help="demo/demo1234 계정과 시연 기록 생성")
    ap.add_argument("--reset", action="store_true", help="저장된 데이터를 지우고 빈 상태로 시작")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", 5000)))
    args = ap.parse_args()

    if args.reset and os.path.exists(DATA_FILE):
        os.remove(DATA_FILE)
    loaded = load_db()
    load_materials()
    if args.demo:
        ensure_demo_user()
    save_db()
    threading.Thread(target=saver_loop, daemon=True).start()
    threading.Thread(target=SIM.run, daemon=True).start()

    print("=" * 60)
    print(f"  BrainLearn MOCK server  ->  http://localhost:{args.port}")
    print(f"  데이터 파일: {'불러옴' if loaded else '새로 만듦'} ({os.path.basename(DATA_FILE)})")
    print(f"  계정 {len(DB['users'])}개 · 자료 {len(DB['materials'])}개 · 세션 {len(DB['sessions'])}개")
    if args.demo:
        print("  데모 계정: demo / demo1234")
    print("=" * 60)
    socketio.run(app, host="0.0.0.0", port=args.port, debug=False, allow_unsafe_werkzeug=True)
