#!/usr/bin/env python3
"""
BrainLearn API 계약 검사기
==========================
실행 중인 백엔드가 API_CONTRACT.md 를 지키는지 자동으로 검사한다.
전부 통과하면 프론트엔드와 바로 연동된다.

    pip install requests "python-socketio[client]" websocket-client
    python contract_test.py                         # http://localhost:5000
    python contract_test.py --base http://127.0.0.1:5000 --only auth,sessions
    python contract_test.py --verbose               # 통과 항목도 출력

- 매번 새 테스트 계정(ct_xxxxx)을 만들고, 끝나면 탈퇴시켜 지운다. 실제 데이터는 건드리지 않는다.
- 학습 자료가 1개 이상 등록돼 있어야 한다 (import_materials.py 먼저 실행).
- 그룹: auth, pages, materials, sessions, wrongnote, analytics, account, device, socket
"""

import argparse
import re
import sys
import time
import uuid

try:
    import requests
except ImportError:  # pragma: no cover
    sys.exit("requests 가 필요합니다: pip install requests")

# ════════════════════════════════════════════════════════════════════
#  미니 스키마 검사기
# ════════════════════════════════════════════════════════════════════
ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class T:
    def __init__(self, name, fn):
        self.name, self.fn = name, fn

    def check(self, v, path):
        return [] if self.fn(v) else [f"{path}: {self.name} 이어야 하는데 {desc(v)}"]


def desc(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return f"bool({v})"
    if isinstance(v, (int, float)):
        return f"{type(v).__name__}({v})"
    if isinstance(v, str):
        return f"str({v[:30]!r})"
    if isinstance(v, list):
        return f"list(len={len(v)})"
    if isinstance(v, dict):
        return "object"
    return type(v).__name__


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


INT = T("int", lambda v: isinstance(v, int) and not isinstance(v, bool))
NUM = T("number", is_num)
STR = T("string", lambda v: isinstance(v, str))
BOOL = T("bool", lambda v: isinstance(v, bool))
ISO = T('ISO 시각 "YYYY-MM-DDTHH:MM:SS"', lambda v: isinstance(v, str) and bool(ISO_RE.match(v)))
DATE = T('날짜 "YYYY-MM-DD"', lambda v: isinstance(v, str) and bool(DATE_RE.match(v)))
PCT = T("0~100 number", lambda v: is_num(v) and -0.0001 <= v <= 100.0001)


class N:  # nullable
    def __init__(self, inner):
        self.inner = inner

    def check(self, v, path):
        return [] if v is None else check(v, self.inner, path)


class OneOf:
    def __init__(self, *vals):
        self.vals = vals

    def check(self, v, path):
        return [] if v in self.vals else [f"{path}: {list(self.vals)} 중 하나여야 하는데 {desc(v)}"]


class ListOf:
    def __init__(self, inner, length=None, min_len=0):
        self.inner, self.length, self.min_len = inner, length, min_len

    def check(self, v, path):
        if not isinstance(v, list):
            return [f"{path}: list 이어야 하는데 {desc(v)}"]
        errs = []
        if self.length is not None and len(v) != self.length:
            errs.append(f"{path}: 길이 {self.length} 이어야 하는데 {len(v)}")
        if len(v) < self.min_len:
            errs.append(f"{path}: 최소 {self.min_len}개 필요한데 {len(v)}")
        for i, item in enumerate(v[:50]):
            errs += check(item, self.inner, f"{path}[{i}]")
        return errs


def check(v, spec, path="$"):
    if isinstance(spec, dict):
        if not isinstance(v, dict):
            return [f"{path}: object 이어야 하는데 {desc(v)}"]
        errs = []
        for k, sub in spec.items():
            if k not in v:
                errs.append(f"{path}.{k}: 키가 없음")
            else:
                errs += check(v[k], sub, f"{path}.{k}")
        return errs
    return spec.check(v, path)


def merge(*dicts):
    out = {}
    for d in dicts:
        out.update(d)
    return out


# ════════════════════════════════════════════════════════════════════
#  계약 스키마 (API_CONTRACT.md 와 1:1)
# ════════════════════════════════════════════════════════════════════
STATE4 = OneOf("focus", "relax", "drowsy", "unknown")
STATE3 = OneOf("focus", "relax", "drowsy")
RATING = OneOf("good", "soso", "bad")
LEVEL = OneOf("easy", "mid", "hard")

ERROR = {"ok": OneOf(False), "error": STR, "msg": STR}
OK = {"ok": OneOf(True)}

USER = {"user_id": INT, "username": STR, "created_at": ISO, "display_name": STR, "school": STR,
        "grade": N(OneOf(1, 2, 3)), "daily_goal_minutes": INT, "session_minutes": INT, "onboarded": BOOL}

MATERIAL = {"material_id": INT, "school": STR, "grade": INT, "subject": STR, "textbook": STR, "unit": STR,
            "category": STR, "title": STR, "file_type": OneOf("pdf", "image", "hwp"),
            "difficulty": OneOf(1, 2, 3, 4), "question_count": N(INT), "file_url": STR}
MATERIAL_BRIEF = {"material_id": INT, "title": STR, "category": STR, "difficulty": OneOf(1, 2, 3, 4), "question_count": N(INT)}
SCORE = {"correct_count": INT, "total_count": INT, "wrong_count": INT, "wrong_rate": PCT, "accuracy": PCT}
MSTAT = {"sessions": INT, "minutes": NUM, "last_studied_at": N(ISO), "avg_attention": N(NUM),
         "last_score": N(SCORE), "best_wrong_rate": N(PCT), "wrong_open": INT}

EEG_BRIEF = {"valid_samples": INT, "avg_attention": N(NUM), "focus_ratio": PCT, "relax_ratio": PCT,
             "drowsy_ratio": PCT, "dominant_state": STATE4}
BY_STATE_ROW = {"count": INT, "ratio": PCT, "avg_attention": N(NUM)}
EEG_DETAIL = merge(EEG_BRIEF, {"total_samples": INT, "avg_meditation": N(NUM), "label_source": OneOf("ml", "rule"),
                               "by_state": {"focus": BY_STATE_ROW, "relax": BY_STATE_ROW, "drowsy": BY_STATE_ROW}})
SESSION_ITEM = {"session_id": INT, "material": N(MATERIAL_BRIEF), "started_at": ISO, "ended_at": N(ISO),
                "duration_seconds": INT, "self_rating": N(RATING), "notes": STR, "score": N(SCORE), "eeg": EEG_BRIEF}
SESSION_DETAIL = merge(SESSION_ITEM, {"eeg": EEG_DETAIL})
SAMPLE = {"t": INT, "timestamp": NUM, "attention": INT, "meditation": INT, "poor_signal": INT,
          "state": STATE4, "rule_label": STR, "ml_label": N(STR)}

WRONGNOTE = {"wrongnote_id": INT,
             "material": N({"material_id": INT, "title": STR, "category": STR, "unit": STR}),
             "session_id": N(INT), "question_num": N(INT), "eeg_state": STATE4, "attention": INT, "note": STR,
             "is_resolved": BOOL, "created_at": ISO, "resolved_at": N(ISO)}
WRONG_LIST = {"items": ListOf(WRONGNOTE),
              "counts": {"open": INT, "resolved": INT,
                         "by_state": {"focus": INT, "relax": INT, "drowsy": INT, "unknown": INT}}}

MODEL_STATUS = {
    "active": N({"trained_at": ISO, "sessions": INT, "samples": INT, "cv_accuracy": PCT, "classes": ListOf(STR),
                 "window_accuracy": N(PCT), "baseline_accuracy": N(PCT), "min_accuracy": NUM, "in_use": BOOL,
                 "reason": N(STR)}),
    "importance": ListOf({"feature": STR, "label": STR, "value": NUM}),
    "progress": {"labeled_sessions": INT, "required_sessions": INT,
                 "ratings": {"good": INT, "soso": INT, "bad": INT}, "ready": BOOL, "message": STR},
    "training": BOOL,
}

BANDS = ("delta", "theta", "lowAlpha", "highAlpha", "lowBeta", "highBeta", "lowGamma", "highGamma")
EEG_FRAME = {"connected": BOOL, "poorSignalLevel": INT, "attention": INT, "meditation": INT,
             "eegPower": {b: INT for b in BANDS}, "ruleState": STATE4, "mlState": N(STATE3),
             "stableState": STATE4, "coachingMessage": STR, "recommendation": LEVEL, "sessionId": N(INT), "ts": NUM}
SYSTEM = {"mode": OneOf("live", "mock"), "version": STR,
          "eeg": {"connected": BOOL, "source": STR, "poor_signal": INT},
          "simulator": {"available": BOOL, "mode": N(STR)}}

DAILY = {"date": DATE, "weekday": STR, "sessions": INT, "minutes": NUM, "avg_attention": N(NUM), "wrong_rate": N(PCT)}
GROUP_WR = N({"sessions": INT, "wrong_rate": N(PCT)})
GRADES = {
    "summary": {"scored_sessions": INT, "total_questions": INT, "total_correct": INT, "avg_wrong_rate": N(PCT),
                "recent_wrong_rate": N(PCT), "prev_wrong_rate": N(PCT), "best_category": N(STR), "worst_category": N(STR)},
    "history": ListOf({"session_id": INT, "started_at": ISO, "material_title": STR, "category": STR,
                       "correct_count": INT, "total_count": INT, "wrong_rate": PCT, "avg_attention": N(NUM),
                       "focus_ratio": PCT, "self_rating": N(RATING), "dominant_state": STATE4}),
    "by_category": ListOf({"category": STR, "sessions": INT, "total_questions": INT, "correct": INT,
                           "wrong_rate": N(PCT), "avg_attention": N(NUM)}),
    "by_rating": {"good": GROUP_WR, "soso": GROUP_WR, "bad": GROUP_WR},
    "by_state": {"focus": GROUP_WR, "relax": GROUP_WR, "drowsy": GROUP_WR},
    "correlation": N({"n": INT, "r": NUM, "slope": NUM, "intercept": NUM}),
}
ANALYSIS = lambda days: {
    "range": {"from": DATE, "to": DATE, "days": OneOf(days)},
    "kpi": {"sessions": INT, "minutes": NUM, "avg_attention": N(NUM), "focus_ratio": N(PCT), "avg_wrong_rate": N(PCT)},
    "daily": ListOf(DAILY, length=days),
    "hourly": ListOf({"hour": INT, "avg_attention": N(NUM), "samples": INT}, length=24),
    "states": {"focus": N(PCT), "relax": N(PCT), "drowsy": N(PCT)},
    "categories": ListOf({"category": STR, "sessions": INT, "minutes": NUM, "avg_attention": N(NUM), "wrong_rate": N(PCT)}),
}
DASHBOARD = {
    "stats": {"total_sessions": INT, "total_minutes": NUM, "today_minutes": NUM, "avg_attention": N(NUM),
              "streak_days": INT, "avg_wrong_rate": N(PCT), "scored_sessions": INT, "wrongnote_open": INT,
              "daily_goal_minutes": INT, "today_sessions": INT},
    "today": N({"session_id": INT, "samples": ListOf({"t": INT, "attention": INT, "state": STATE4})}),
    "recent": ListOf(SESSION_ITEM),
    "weekly": ListOf(DAILY, length=7),
    "model": MODEL_STATUS,
}
COACHING = {
    "tone": OneOf("positive", "neutral", "caution", "first"), "headline": STR, "message": STR,
    "best_hour": N(INT), "recommended_minutes": INT,
    "tips": ListOf({"type": OneOf("positive", "info", "caution"), "icon": STR, "title": STR, "desc": STR}),
    "plan": ListOf({"step": INT, "title": STR, "desc": STR, "done": BOOL, "action": N({"label": STR, "href": STR})}),
}
RECOMMEND = {"basis": OneOf("live", "history", "first"), "state": STATE4, "level": LEVEL, "reason": STR,
             "items": ListOf(merge(MATERIAL, {"reason": STR, "tag": OneOf("wrong", "state", "review")}))}

PAGES_PRIVATE = ["/dashboard", "/session", "/report", "/materials", "/history", "/wrongnote", "/grade",
                 "/analysis", "/coaching", "/settings", "/welcome"]
PAGES_PUBLIC = ["/", "/login", "/register", "/help"]


# ════════════════════════════════════════════════════════════════════
#  실행기
# ════════════════════════════════════════════════════════════════════
class Runner:
    def __init__(self, base, verbose):
        self.base = base.rstrip("/")
        self.verbose = verbose
        self.passed = self.failed = self.skipped = 0
        self.failures = []
        self.group = ""

    # --- 보고 -------------------------------------------------------
    def ok(self, name):
        self.passed += 1
        if self.verbose:
            print(f"  \033[32m✓\033[0m {name}")

    def fail(self, name, details):
        self.failed += 1
        details = details if isinstance(details, list) else [details]
        self.failures.append((self.group, name, details))
        print(f"  \033[31m✗ {name}\033[0m")
        for d in details[:8]:
            print(f"      → {d}")
        if len(details) > 8:
            print(f"      → … 외 {len(details) - 8}건")

    def skip(self, name, why):
        self.skipped += 1
        print(f"  \033[33m- {name} (건너뜀: {why})\033[0m")

    def expect(self, name, cond, detail=""):
        (self.ok(name) if cond else self.fail(name, detail or "조건 불만족"))
        return cond

    # --- HTTP -------------------------------------------------------
    def new_client(self):
        s = requests.Session()
        s.headers["Accept"] = "application/json"
        return s

    def call(self, client, method, path, name=None, status=200, schema=None, **kw):
        """요청 → 상태코드 · JSON · 스키마 검사. 응답 JSON(또는 None) 반환"""
        name = name or f"{method} {path}"
        kw.setdefault("allow_redirects", False)
        kw.setdefault("timeout", 15)
        try:
            r = client.request(method, self.base + path, **kw)
        except requests.RequestException as e:
            self.fail(name, f"요청 실패: {e}")
            return None
        statuses = status if isinstance(status, (list, tuple)) else [status]
        data = None
        if "application/json" in r.headers.get("Content-Type", ""):
            try:
                data = r.json()
            except ValueError:
                pass
        errs = []
        if r.status_code not in statuses:
            errs.append(f"상태코드 {statuses} 이어야 하는데 {r.status_code}" + (f" — {data.get('msg')}" if isinstance(data, dict) and data.get("msg") else ""))
        if schema is not None:
            if data is None:
                errs.append(f"JSON 응답이 아님 (Content-Type: {r.headers.get('Content-Type')})")
            else:
                errs += check(data, schema)
        if errs:
            self.fail(name, errs)
        else:
            self.ok(name)
        return data

    def register(self, client, username, password="ctpass1234"):
        return self.call(client, "POST", "/register", f"POST /register ({username})", 201,
                         {"ok": OneOf(True), "redirect": OneOf("/welcome")},
                         json={"username": username, "password": password})


# ════════════════════════════════════════════════════════════════════
#  검사 시나리오
# ════════════════════════════════════════════════════════════════════
class Ctx:
    def __init__(self):
        self.users = []          # (client, username, password)
        self.c = None            # 메인 테스트 계정 클라이언트
        self.username = None
        self.password = "ctpass1234"
        self.material = None
        self.sid = None


def uname():
    return "ct_" + uuid.uuid4().hex[:10]


def ensure_user(R, ctx):
    if ctx.c:
        return
    ctx.c = R.new_client()
    ctx.username = uname()
    R.register(ctx.c, ctx.username, ctx.password)
    ctx.users.append((ctx.c, ctx.username, ctx.password))


def ensure_material(R, ctx):
    if ctx.material:
        return True
    ensure_user(R, ctx)
    d = ctx.c.get(R.base + "/api/materials", timeout=15).json()
    items = d.get("items") or []
    scored = [m for m in items if m.get("question_count")]
    ctx.material = (scored or items or [None])[0]
    return ctx.material is not None


def ensure_session(R, ctx):
    """종료된 세션 1개 보장 (16/20, good)"""
    if ctx.sid:
        return
    ensure_material(R, ctx)
    r = ctx.c.post(R.base + "/api/session/start", json={"material_id": ctx.material["material_id"]}, timeout=15)
    if r.status_code == 409:
        ctx.c.post(R.base + "/api/session/cancel", timeout=15)
        r = ctx.c.post(R.base + "/api/session/start", json={"material_id": ctx.material["material_id"]}, timeout=15)
    ctx.sid = r.json()["session_id"]
    time.sleep(2)
    ctx.c.post(R.base + "/api/session/end", json={"self_rating": "good", "correct_count": 16, "total_count": 20}, timeout=15)


# --- auth -----------------------------------------------------------
def t_auth(R, ctx):
    anon = R.new_client()
    d = R.call(anon, "GET", "/api/me", "미로그인 /api/me → 401 JSON", 401, ERROR)
    R.expect("401 error 코드 = unauthorized", d and d.get("error") == "unauthorized", f"error={d and d.get('error')}")
    R.call(anon, "POST", "/register", "잘못된 아이디 형식 → 400", 400, ERROR, json={"username": "a!", "password": "ctpass1234"})
    R.call(anon, "POST", "/register", "짧은 비밀번호 → 400", 400, ERROR, json={"username": uname(), "password": "short"})

    ensure_user(R, ctx)
    me = R.call(ctx.c, "GET", "/api/me", "가입 직후 자동 로그인 → /api/me", 200, USER)
    R.expect("새 계정 onboarded = false", me and me.get("onboarded") is False)
    R.call(R.new_client(), "POST", "/register", "아이디 중복(대소문자 무시) → 409", 409, ERROR,
           json={"username": ctx.username.upper(), "password": "ctpass1234"})
    d = R.call(anon, "GET", f"/api/auth/check?username={ctx.username}", "아이디 확인(사용 중)", 200, {"available": BOOL})
    R.expect("사용 중인 아이디 available=false", d and d.get("available") is False)
    d = R.call(anon, "GET", f"/api/auth/check?username={uname()}", "아이디 확인(미사용)", 200, {"available": BOOL})
    R.expect("새 아이디 available=true", d and d.get("available") is True)

    R.call(ctx.c, "PATCH", "/api/me", "PATCH /api/me 범위 밖 목표 → 400", 400, ERROR, json={"daily_goal_minutes": 5})
    d = R.call(ctx.c, "PATCH", "/api/me", "PATCH /api/me 프로필 저장", 200, {"ok": OneOf(True), "user": USER},
               json={"display_name": "검사봇", "school": "서원고", "grade": 2, "daily_goal_minutes": 90, "session_minutes": 25})
    if d:
        u = d["user"]
        R.expect("PATCH 값이 반영됨", (u["display_name"], u["grade"], u["daily_goal_minutes"], u["session_minutes"]) == ("검사봇", 2, 90, 25),
                 f"{u}")

    # 로그아웃 → 로그인
    r = ctx.c.get(R.base + "/logout", allow_redirects=False, timeout=15)
    R.expect("GET /logout → 302 /login", r.status_code in (302, 303) and "/login" in r.headers.get("Location", ""), f"{r.status_code} {r.headers.get('Location')}")
    R.call(ctx.c, "GET", "/api/me", "로그아웃 후 /api/me → 401", 401, ERROR)
    R.call(ctx.c, "POST", "/login", "틀린 비밀번호 → 401", 401, ERROR, json={"username": ctx.username, "password": "wrongpass"})
    d = R.call(ctx.c, "POST", "/login", "로그인 (온보딩 전)", 200,
               {"ok": OneOf(True), "user": {"user_id": INT, "username": STR}, "redirect": OneOf("/welcome")},
               json={"username": ctx.username, "password": ctx.password})
    R.call(ctx.c, "PATCH", "/api/me", "온보딩 완료 처리", 200, {"ok": OneOf(True), "user": USER}, json={"onboarded": True})
    ctx.c.get(R.base + "/logout", timeout=15)
    R.call(ctx.c, "POST", "/login", "로그인 (온보딩 후) → redirect /dashboard", 200,
           {"ok": OneOf(True), "redirect": OneOf("/dashboard")}, json={"username": ctx.username, "password": ctx.password, "remember": True})

    R.call(ctx.c, "POST", "/api/me/password", "현재 비밀번호 틀림 → 403", 403, ERROR,
           json={"current_password": "nope", "new_password": "newpass1234"})
    R.call(ctx.c, "POST", "/api/me/password", "비밀번호 변경", 200, OK,
           json={"current_password": ctx.password, "new_password": "newpass1234"})
    ctx.password = "newpass1234"
    ctx.users[0] = (ctx.c, ctx.username, ctx.password)
    R.call(R.new_client(), "POST", "/login", "새 비밀번호로 로그인", 200, {"ok": OneOf(True)},
           json={"username": ctx.username, "password": ctx.password})


# --- pages ----------------------------------------------------------
def t_pages(R, ctx):
    anon = R.new_client()
    anon.headers["Accept"] = "text/html"
    for p in PAGES_PUBLIC:
        r = anon.get(R.base + p, allow_redirects=False, timeout=15)
        R.expect(f"공개 페이지 {p} → 200 HTML", r.status_code == 200 and "text/html" in r.headers.get("Content-Type", ""),
                 f"{r.status_code} {r.headers.get('Content-Type')}")
    for p in PAGES_PRIVATE:
        r = anon.get(R.base + p, allow_redirects=False, timeout=15)
        loc = r.headers.get("Location", "")
        R.expect(f"미로그인 {p} → 302 /login?next=", r.status_code in (302, 303) and "/login" in loc and "next=" in loc,
                 f"{r.status_code} Location={loc!r}")
    ensure_user(R, ctx)
    for p in PAGES_PRIVATE + PAGES_PUBLIC:
        r = ctx.c.get(R.base + p, allow_redirects=False, timeout=15, headers={"Accept": "text/html"})
        if p in ("/login", "/register"):
            R.expect(f"로그인 상태 {p} → /dashboard 로 이동", r.status_code in (302, 303) and "/dashboard" in r.headers.get("Location", ""),
                     f"{r.status_code} {r.headers.get('Location')}")
            continue
        body = r.text if r.status_code == 200 else ""
        errs = []
        if r.status_code != 200:
            errs.append(f"상태코드 {r.status_code}" + (" — 500이면 url_for endpoint 이름이 다를 가능성이 큼 (지침서 §3-①)" if r.status_code == 500 else ""))
        elif "BrainLearn" not in body:
            errs.append("HTML에 BrainLearn 이 없음 (템플릿이 렌더링되지 않음)")
        elif "/static/js/core.js" not in body:
            errs.append("core.js 가 로드되지 않음 (base 템플릿/static 경로 확인)")
        (R.fail(f"로그인 상태 {p} 렌더링", errs) if errs else R.ok(f"로그인 상태 {p} 렌더링"))
    r = ctx.c.get(R.base + "/this-page-does-not-exist", timeout=15, headers={"Accept": "text/html"})
    R.expect("없는 페이지 → 404", r.status_code == 404, f"{r.status_code}")
    R.call(ctx.c, "GET", "/api/this-does-not-exist", "없는 API → 404 JSON", 404, ERROR)
    for asset in ("/static/css/app.css", "/static/js/core.js", "/static/js/vendor/socket.io.min.js", "/static/img/logo-mark.png"):
        r = ctx.c.get(R.base + asset, timeout=15)
        R.expect(f"정적 파일 {asset}", r.status_code == 200, f"{r.status_code}")


# --- materials ------------------------------------------------------
def t_materials(R, ctx):
    ensure_user(R, ctx)
    d = R.call(ctx.c, "GET", "/api/materials", schema={
        "items": ListOf(merge(MATERIAL, {"stats": MSTAT}), min_len=1),
        "categories": ListOf({"name": STR, "count": INT, "difficulty": INT}, min_len=1)})
    if not d or not d.get("items"):
        R.skip("자료 세부 검사", "등록된 자료가 없음 — import_materials.py 를 먼저 실행")
        return
    ensure_material(R, ctx)
    cat = d["items"][0]["category"]
    f = R.call(ctx.c, "GET", f"/api/materials?category={cat}", f"자료 카테고리 필터({cat})", 200, {"items": ListOf(MATERIAL)})
    if f:
        R.expect("필터 결과가 전부 같은 카테고리", all(m["category"] == cat for m in f["items"]))
    mid = ctx.material["material_id"]
    R.call(ctx.c, "GET", f"/api/materials/{mid}", schema=MATERIAL)
    R.call(ctx.c, "GET", "/api/materials/99999999", "없는 자료 → 404 JSON", 404, ERROR)
    r = ctx.c.get(R.base + f"/materials/file/{mid}", timeout=30)
    ct = r.headers.get("Content-Type", "")
    R.expect(f"GET /materials/file/{mid} 파일 서빙", r.status_code == 200 and any(x in ct for x in ("pdf", "image", "octet")),
             f"{r.status_code} {ct}")
    rec = R.call(ctx.c, "GET", "/api/materials/recommend?limit=3", schema=RECOMMEND)
    if rec:
        R.expect("recommend limit 지킴", len(rec["items"]) <= 3, f"len={len(rec['items'])}")


# --- sessions -------------------------------------------------------
def t_sessions(R, ctx):
    ensure_user(R, ctx)
    if not ensure_material(R, ctx):
        R.skip("세션 검사", "등록된 자료가 없음")
        return
    mid = ctx.material["material_id"]
    R.call(ctx.c, "GET", "/api/session/active", "활성 세션 없음", 200, {"active": OneOf(False)})
    s = R.call(ctx.c, "POST", "/api/session/start", "세션 시작", 200, {"session_id": INT, "started_at": ISO}, json={"material_id": mid})
    if not s:
        return
    sid = s["session_id"]
    d = R.call(ctx.c, "POST", "/api/session/start", "중복 시작 → 409 already_active", 409, merge(ERROR, {"session_id": INT}), json={"material_id": mid})
    R.expect("409 에 진행 중 session_id 포함", d and d.get("session_id") == sid)
    a = R.call(ctx.c, "GET", "/api/session/active", "활성 세션 조회", 200,
               {"active": OneOf(True), "session_id": INT, "material_id": N(INT), "started_at": ISO, "elapsed_seconds": INT})
    R.expect("활성 세션 id 일치", a and a.get("session_id") == sid)
    d = R.call(ctx.c, "GET", f"/api/session/{sid}", "진행 중 세션 상세 조회 가능", 200, SESSION_DETAIL)
    R.expect("진행 중 ended_at = null", d and d.get("ended_at") is None)
    time.sleep(3)
    R.call(ctx.c, "POST", "/api/session/end", "자가평가 없음 → 400", 400, ERROR, json={"correct_count": 1, "total_count": 2})
    R.call(ctx.c, "POST", "/api/session/end", "맞은 개수 > 전체 → 400", 400, ERROR, json={"self_rating": "good", "correct_count": 21, "total_count": 20})
    R.call(ctx.c, "POST", "/api/session/end", "성적 한쪽만 → 400", 400, ERROR, json={"self_rating": "good", "correct_count": 5})
    R.call(ctx.c, "POST", "/api/session/end", "전체 문항 0 → 400", 400, ERROR, json={"self_rating": "good", "correct_count": 0, "total_count": 0})
    e = R.call(ctx.c, "POST", "/api/session/end", "세션 종료 (16/20)", 200,
               {"ok": OneOf(True), "session_id": INT, "score": SCORE, "labeled_samples": INT, "model": {"retrain_queued": BOOL}},
               json={"self_rating": "good", "correct_count": 16, "total_count": 20, "notes": "contract test"})
    if e:
        R.expect("오답률 계산 (4/20 → 20.0%, 정답률 80.0%)", e["score"]["wrong_rate"] == 20.0 and e["score"]["accuracy"] == 80.0 and e["score"]["wrong_count"] == 4,
                 f"{e['score']}")
    ctx.sid = sid
    R.call(ctx.c, "POST", "/api/session/end", "이미 종료 → 400 no_active_session", 400, ERROR, json={"self_rating": "good"})

    d = R.call(ctx.c, "GET", f"/api/session/{sid}", "종료 세션 상세", 200, SESSION_DETAIL)
    if d:
        R.expect("상세: self_rating/notes/score 저장됨", d["self_rating"] == "good" and d["notes"] == "contract test" and d["score"]["correct_count"] == 16, f"{d.get('self_rating')} {d.get('notes')} {d.get('score')}")
    smp = R.call(ctx.c, "GET", f"/api/session/{sid}/samples?max=50", schema={"items": ListOf(SAMPLE), "downsampled": BOOL})
    if smp:
        R.expect("samples max 지킴", len(smp["items"]) <= 50, f"len={len(smp['items'])}")

    # 두 번째 세션 (6/10, bad) — 가중 평균 검사용
    s2 = ctx.c.post(R.base + "/api/session/start", json={"material_id": None}, timeout=15).json().get("session_id")
    R.expect("자료 없이(자유 학습) 시작", isinstance(s2, int))
    R.call(ctx.c, "POST", "/api/session/end", "자유 학습 종료 (6/10, bad)", 200, {"ok": OneOf(True), "score": SCORE},
           json={"self_rating": "bad", "correct_count": 6, "total_count": 10})

    lst = R.call(ctx.c, "GET", "/api/sessions?limit=10", schema={"items": ListOf(SESSION_ITEM), "total": INT})
    if lst:
        R.expect("세션 목록 최신순", [x["session_id"] for x in lst["items"]][:2] == [s2, sid], f"{[x['session_id'] for x in lst['items']][:2]}")
        free = next((x for x in lst["items"] if x["session_id"] == s2), None)
        R.expect("자유 학습 세션 material = null", free is not None and free["material"] is None)
    for q, expect_total in (("rating=good", 1), ("rating=bad", 1), ("rating=soso", 0), ("scored=1", 2), ("scored=0", 0),
                            (f"material_id={mid}", 1), ("category=" + requests.utils.quote("자유 학습"), 1), ("days=1", 2)):
        d = R.call(ctx.c, "GET", f"/api/sessions?{q}", f"세션 필터 {q}", 200, {"items": ListOf(SESSION_ITEM), "total": INT})
        if d:
            R.expect(f"세션 필터 {q} → total {expect_total}", d["total"] == expect_total, f"total={d['total']}")
    g = R.call(ctx.c, "GET", "/api/grades", "성적 가중 평균용 조회", 200, GRADES)
    if g:
        R.expect("평균 오답률 = 문항 수 가중 ((4+4)/30 = 26.7%)", g["summary"]["avg_wrong_rate"] == 26.7,
                 f"avg_wrong_rate={g['summary']['avg_wrong_rate']} (단순 평균이면 30.0)")

    p = R.call(ctx.c, "PUT", f"/api/session/{sid}/score", "성적 수정 (17/20)", 200, {"ok": OneOf(True), "score": SCORE},
               json={"correct_count": 17, "total_count": 20})
    if p:
        R.expect("수정된 오답률 15.0%", p["score"]["wrong_rate"] == 15.0, f"{p['score']}")
    R.call(ctx.c, "PUT", f"/api/session/{sid}/score", "성적 수정 잘못된 값 → 400", 400, ERROR, json={"correct_count": 3, "total_count": 501})
    R.call(ctx.c, "DELETE", f"/api/session/{s2}/score", "성적 삭제", 200, OK)
    d = ctx.c.get(R.base + f"/api/session/{s2}", timeout=15).json()
    R.expect("성적 삭제 후 score = null", d.get("score") is None, f"{d.get('score')}")

    c = ctx.c.post(R.base + "/api/session/start", json={"material_id": mid}, timeout=15).json().get("session_id")
    R.call(ctx.c, "POST", "/api/session/cancel", "세션 기록 없이 취소", 200, OK)
    R.call(ctx.c, "GET", f"/api/session/{c}", "취소된 세션 → 404", 404, ERROR)
    R.call(ctx.c, "POST", "/api/session/cancel", "취소할 세션 없음 → 400", 400, ERROR)
    R.call(ctx.c, "DELETE", f"/api/session/{s2}", "세션 삭제", 200, OK)
    R.call(ctx.c, "GET", f"/api/session/{s2}", "삭제된 세션 → 404", 404, ERROR)


# --- wrongnote ------------------------------------------------------
def t_wrongnote(R, ctx):
    ensure_user(R, ctx)
    if not ensure_material(R, ctx):
        R.skip("오답노트 검사", "등록된 자료가 없음")
        return
    ensure_session(R, ctx)
    mid = ctx.material["material_id"]
    before = ctx.c.get(R.base + "/api/wrongnote?status=all", timeout=15).json()
    d = R.call(ctx.c, "POST", "/api/wrongnote", "오답 여러 문항 등록", 201, {"ok": OneOf(True), "created": ListOf(INT, length=3)},
               json={"material_id": mid, "session_id": ctx.sid, "question_nums": [3, 7, 12], "eeg_state": "drowsy", "attention": 31, "note": "ct"})
    R.call(ctx.c, "POST", "/api/wrongnote", "문항 번호 없이 1건", 201, {"ok": OneOf(True), "created": ListOf(INT, length=1)},
           json={"material_id": None, "session_id": None, "question_nums": [], "eeg_state": "unknown"})
    lst = R.call(ctx.c, "GET", "/api/wrongnote?status=open", "미해결 오답 목록", 200, WRONG_LIST)
    if lst:
        R.expect("미해결 수 +4", lst["counts"]["open"] == before["counts"]["open"] + 4, f"{before['counts']['open']} → {lst['counts']['open']}")
        R.expect("졸음 상태 집계 +3", lst["counts"]["by_state"]["drowsy"] >= 3)
    if not d:
        return
    wid = d["created"][0]
    p = R.call(ctx.c, "PATCH", f"/api/wrongnote/{wid}", "해결 처리", 200, {"ok": OneOf(True), "item": WRONGNOTE}, json={"is_resolved": True})
    if p:
        R.expect("해결 처리 → is_resolved, resolved_at", p["item"]["is_resolved"] is True and p["item"]["resolved_at"] is not None)
    r = R.call(ctx.c, "GET", "/api/wrongnote?status=resolved", "해결된 목록", 200, WRONG_LIST)
    if r:
        R.expect("해결된 목록에 포함", any(x["wrongnote_id"] == wid for x in r["items"]))
    p = R.call(ctx.c, "PATCH", f"/api/wrongnote/{wid}", "되돌리기 + 메모 수정", 200, {"ok": OneOf(True), "item": WRONGNOTE},
               json={"is_resolved": False, "note": "수정됨"})
    if p:
        R.expect("되돌리기 → resolved_at = null, 메모 반영", p["item"]["resolved_at"] is None and p["item"]["note"] == "수정됨")
    R.call(ctx.c, "DELETE", f"/api/wrongnote/{wid}", "오답 삭제", 200, OK)
    R.call(ctx.c, "PATCH", f"/api/wrongnote/{wid}", "삭제된 오답 → 404", 404, ERROR, json={"note": "x"})


# --- analytics ------------------------------------------------------
def t_analytics(R, ctx):
    ensure_user(R, ctx)
    if ensure_material(R, ctx):
        ensure_session(R, ctx)
    R.call(ctx.c, "GET", "/api/grades", schema=GRADES)
    R.call(ctx.c, "GET", "/api/grades?days=30", schema=GRADES)
    for days in (7, 30, 90):
        R.call(ctx.c, "GET", f"/api/analysis/overview?days={days}", schema=ANALYSIS(days))
    d = R.call(ctx.c, "GET", "/api/dashboard", schema=DASHBOARD)
    if d:
        R.expect("dashboard.weekly 마지막 날 = 오늘", d["weekly"][-1]["date"] == time.strftime("%Y-%m-%d"), f"{d['weekly'][-1]['date']}")
    R.call(ctx.c, "GET", "/api/coaching", schema=COACHING)
    m = R.call(ctx.c, "GET", "/api/model", schema=MODEL_STATUS)
    if m and not m["progress"]["ready"]:
        R.call(ctx.c, "POST", "/api/model/retrain", "조건 미충족 재학습 → 400 not_ready", 400, ERROR)
    if m and m["active"]:
        a = m["active"]
        R.expect("model.active: in_use=false 면 reason 있음", a["in_use"] or bool(a["reason"]), f"{a}")
    R.call(ctx.c, "GET", "/api/system", schema=SYSTEM)
    R.call(ctx.c, "GET", "/api/eeg", schema=EEG_FRAME)


# --- account --------------------------------------------------------
def t_account(R, ctx):
    ensure_user(R, ctx)
    if ensure_material(R, ctx):
        ensure_session(R, ctx)
    r = ctx.c.get(R.base + "/api/export/sessions.csv", timeout=30)
    text = r.content.decode("utf-8-sig", errors="replace")
    R.expect("CSV 내보내기 (text/csv, 헤더에 세션ID)", r.status_code == 200 and "text/csv" in r.headers.get("Content-Type", "") and text.startswith("세션ID"),
             f"{r.status_code} {r.headers.get('Content-Type')} {text[:40]!r}")
    R.expect("CSV UTF-8 BOM (엑셀 한글)", r.content[:3] == b"\xef\xbb\xbf")

    other = R.new_client()
    oname = uname()
    R.register(other, oname)
    ctx.users.append((other, oname, "ctpass1234"))
    if ctx.sid:
        R.call(other, "GET", f"/api/session/{ctx.sid}", "다른 사용자 세션 접근 → 404", 404, ERROR)
        R.call(other, "PUT", f"/api/session/{ctx.sid}/score", "다른 사용자 세션 성적 수정 → 404", 404, ERROR, json={"correct_count": 1, "total_count": 2})
    wl = ctx.c.get(R.base + "/api/wrongnote?status=all", timeout=15).json().get("items") or []
    if wl:
        R.call(other, "PATCH", f"/api/wrongnote/{wl[0]['wrongnote_id']}", "다른 사용자 오답 수정 → 404", 404, ERROR, json={"note": "x"})
    d = other.get(R.base + "/api/sessions", timeout=15).json()
    R.expect("다른 사용자 목록에 내 세션 없음", d.get("total") == 0, f"total={d.get('total')}")

    R.call(other, "DELETE", "/api/me", "탈퇴 비밀번호 틀림 → 403", 403, ERROR, json={"password": "nope"})
    R.call(other, "DELETE", "/api/me", "회원 탈퇴", 200, OK, json={"password": "ctpass1234"})
    R.call(other, "GET", "/api/me", "탈퇴 후 /api/me → 401", 401, ERROR)
    R.call(R.new_client(), "POST", "/login", "탈퇴한 계정 로그인 → 401", 401, ERROR, json={"username": oname, "password": "ctpass1234"})
    ctx.users = [u for u in ctx.users if u[1] != oname]


# --- device (EEG 브리지 토큰) --------------------------------------------
DEVICE = {"issued": BOOL, "created_at": N(ISO), "last_seen": N(ISO), "connected": BOOL}


def t_device(R, ctx):
    ensure_user(R, ctx)
    d = R.call(ctx.c, "GET", "/api/device/token", "기기 토큰 상태 (미발급)", 200, DEVICE)
    R.expect("미발급 issued=false", d and d["issued"] is False)
    t = R.call(ctx.c, "POST", "/api/device/token", "기기 토큰 발급", 201, merge(OK, {"token": STR}, DEVICE))
    if t:
        R.expect("토큰은 20자 이상 문자열", isinstance(t["token"], str) and len(t["token"]) >= 20)
        R.expect("발급 직후 issued=true", t["issued"] is True)
    t2 = R.call(ctx.c, "POST", "/api/device/token", "토큰 재발급 (이전 토큰 무효)", 201, merge(OK, {"token": STR}))
    if t and t2:
        R.expect("재발급 토큰은 이전과 다름", t["token"] != t2["token"])
    d = R.call(ctx.c, "GET", "/api/device/token", "기기 토큰 상태 (발급됨)", 200, DEVICE)
    R.expect("발급됨 created_at 있음", d and d["issued"] is True and d["created_at"])
    R.call(ctx.c, "DELETE", "/api/device/token", "토큰 무효화", 200, OK)
    d = R.call(ctx.c, "GET", "/api/device/token", "무효화 후 상태", 200, DEVICE)
    R.expect("무효화 후 issued=false", d and d["issued"] is False)
    R.call(R.new_client(), "GET", "/api/device/token", "미로그인 토큰 조회 → 401", 401, ERROR)


# --- socket ---------------------------------------------------------
def t_socket(R, ctx):
    try:
        import socketio  # python-socketio
    except ImportError:
        R.skip("Socket.IO eeg_data", 'pip install "python-socketio[client]" websocket-client')
        return
    try:
        import websocket  # noqa: F401  (websocket-client)
    except ImportError:
        R.skip("Socket.IO eeg_data", "pip install websocket-client")
        return
    ensure_user(R, ctx)
    got = {}
    sio = socketio.Client(reconnection=False)

    @sio.on("eeg_data")
    def _on(data):
        got.setdefault("frame", data)

    cookie = "; ".join(f"{k}={v}" for k, v in ctx.c.cookies.get_dict().items())
    try:
        sio.connect(R.base, headers={"Cookie": cookie}, transports=["websocket"], wait_timeout=10)
    except Exception as e:
        R.fail("Socket.IO 연결", f"{e}")
        return
    R.ok("Socket.IO 연결")
    t0 = time.time()
    while "frame" not in got and time.time() - t0 < 6:
        time.sleep(0.2)
    sio.disconnect()
    if "frame" not in got:
        R.fail("eeg_data 수신 (6초 이내)", "이벤트가 오지 않음 — 연결 시 최신 프레임을 바로 emit 해야 함 (계약서 §3)")
        return
    errs = check(got["frame"], EEG_FRAME)
    (R.fail("eeg_data 형식", errs) if errs else R.ok("eeg_data 형식"))


GROUPS = [("auth", t_auth), ("pages", t_pages), ("materials", t_materials), ("sessions", t_sessions),
          ("wrongnote", t_wrongnote), ("analytics", t_analytics), ("account", t_account), ("device", t_device),
          ("socket", t_socket)]
GROUP_TITLE = {"auth": "인증 · 계정", "pages": "페이지 · 라우트 이름", "materials": "학습 자료", "sessions": "학습 세션 · 성적",
               "wrongnote": "오답노트", "analytics": "분석 · 대시보드 · 코칭 · 모델", "account": "내보내기 · 권한 · 탈퇴",
               "device": "EEG 브리지 기기 토큰", "socket": "실시간 EEG"}


def cleanup(R, ctx):
    for client, name, pw in ctx.users:
        try:
            client.post(R.base + "/api/session/cancel", timeout=10)
            r = client.delete(R.base + "/api/me", json={"password": pw}, timeout=10)
            if r.status_code != 200:
                c2 = R.new_client()
                c2.post(R.base + "/login", json={"username": name, "password": pw}, timeout=10)
                c2.delete(R.base + "/api/me", json={"password": pw}, timeout=10)
        except requests.RequestException:
            pass


def main():
    ap = argparse.ArgumentParser(description="BrainLearn API 계약 검사기")
    ap.add_argument("--base", default="http://localhost:5000", help="검사할 서버 주소")
    ap.add_argument("--only", default="", help="쉼표로 구분한 그룹: " + ",".join(g for g, _ in GROUPS))
    ap.add_argument("--verbose", "-v", action="store_true", help="통과 항목도 출력")
    args = ap.parse_args()

    R = Runner(args.base, args.verbose)
    try:
        requests.get(R.base + "/", timeout=5)
    except requests.RequestException:
        sys.exit(f"서버에 연결할 수 없습니다: {R.base}")

    only = {g.strip() for g in args.only.split(",") if g.strip()}
    unknown = only - {g for g, _ in GROUPS}
    if unknown:
        sys.exit(f"알 수 없는 그룹: {', '.join(unknown)}")

    print(f"\nBrainLearn 계약 검사 → {R.base}\n")
    ctx = Ctx()
    try:
        for name, fn in GROUPS:
            if only and name not in only:
                continue
            R.group = name
            print(f"[{name}] {GROUP_TITLE[name]}")
            try:
                fn(R, ctx)
            except Exception as e:  # 시나리오 자체가 깨진 경우
                R.fail(f"{name} 시나리오 중단", f"{type(e).__name__}: {e}")
            print()
    finally:
        cleanup(R, ctx)

    total = R.passed + R.failed
    print("─" * 60)
    if R.failed:
        print(f"\033[31m실패 {R.failed}\033[0m / 통과 {R.passed} / 전체 {total}" + (f" / 건너뜀 {R.skipped}" if R.skipped else ""))
        by_group = {}
        for g, _, _ in R.failures:
            by_group[g] = by_group.get(g, 0) + 1
        print("그룹별 실패: " + ", ".join(f"{g} {n}" for g, n in by_group.items()))
        print("→ API_CONTRACT.md 와 mock_server.py 의 같은 라우트를 비교해서 고치세요.")
        sys.exit(1)
    print(f"\033[32m전부 통과 {R.passed}/{total}\033[0m" + (f" (건너뜀 {R.skipped})" if R.skipped else "") + " — 프론트엔드와 연동 준비 완료")


if __name__ == "__main__":
    main()
