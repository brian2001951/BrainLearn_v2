"""인증: 로그인 · 가입 · 로그아웃 · /api/me · 비밀번호 변경 · 탈퇴.

비밀번호 해시는 세 종류를 모두 받는다 (예전 v1 DB에서 옮긴 계정 호환).
- bcrypt  `$2b$...`
- werkzeug `scrypt:...` / `pbkdf2:...`  (새 계정은 werkzeug scrypt로 저장)
- `!` 로 시작 → 로그인 불가 계정
"""
import os
import re
import threading
import time
from collections import deque
from functools import wraps

from flask import Blueprint, g, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

import config
import db
from services import err, iso, now

bp = Blueprint("auth", __name__)

USERNAME_RE = re.compile(r"[A-Za-z0-9_]{4,20}")
USER_COLS = ("user_id, username, password_hash, display_name, school, grade, daily_goal_minutes, "
             "session_minutes, onboarded, created_at")


# ─── 로그인 시도 제한 (무차별 대입 방지) ──────────────────────────────
# 같은 아이디로 LOGIN_WINDOW_SEC 안에 LOGIN_MAX_FAILS 번 실패하면 (IP 기준은 4배) 창이 지날 때까지 429 를 준다. 메모리에만 둔다.
_fails = {}            # key -> deque[timestamps]
_fails_lock = threading.Lock()


def _throttle_keys():
    name = ((request.get_json(silent=True) or {}).get("username") or "").strip().lower()
    return [f"u:{name}" if name else None, f"ip:{request.remote_addr or '?'}"]


def login_blocked():
    """잠겨 있으면 남은 초, 아니면 0"""
    cut = time.time() - config.LOGIN_WINDOW_SEC
    with _fails_lock:
        for k in _throttle_keys():
            if not k or k not in _fails:
                continue
            q = _fails[k]
            while q and q[0] < cut:
                q.popleft()
            # IP 기준은 한 교실(공유 IP)에서 여러 명이 틀려도 잠기지 않게 아이디 기준보다 4배 느슨하게
            limit = config.LOGIN_MAX_FAILS * (4 if k.startswith("ip:") else 1)
            if len(q) >= limit:
                return max(1, int(q[0] + config.LOGIN_WINDOW_SEC - time.time()))
    return 0


def login_failed():
    t = time.time()
    with _fails_lock:
        for k in _throttle_keys():
            if k:
                _fails.setdefault(k, deque()).append(t)
        if len(_fails) > 5000:      # 메모리 보호: 오래된 키 정리
            cut = t - config.LOGIN_WINDOW_SEC
            for k in [k for k, q in _fails.items() if not q or q[-1] < cut]:
                _fails.pop(k, None)


def login_succeeded():
    # 아이디 기준 실패 기록만 지운다. IP 기준은 창이 지나며 자연히 풀린다 (자기 계정으로 로그인해서 IP 카운터를 리셋하는 우회 방지)
    with _fails_lock:
        k = _throttle_keys()[0]
        if k:
            _fails.pop(k, None)


# ─── 비밀번호 ────────────────────────────────────────────────────────
def hash_password(pw):
    return generate_password_hash(pw)


def verify_password(stored, pw):
    if not stored or stored.startswith("!") or not pw:
        return False
    if stored.startswith(("$2a$", "$2b$", "$2y$")):
        try:
            import bcrypt
        except ImportError:
            print("[AUTH] bcrypt 패키지가 없어 예전(bcrypt) 계정을 확인할 수 없습니다: pip install bcrypt")
            return False
        try:
            return bcrypt.checkpw(pw.encode("utf-8"), stored.encode("utf-8"))
        except ValueError:
            return False
    try:
        return check_password_hash(stored, pw)
    except (ValueError, TypeError):
        return False


# ─── 현재 사용자 ─────────────────────────────────────────────────────
def get_user(uid):
    return db.row(f"SELECT {USER_COLS} FROM users WHERE user_id = :uid", uid=uid)


def current_user():
    if "user" not in g:
        uid = session.get("user_id")
        g.user = get_user(uid) if uid else None
    return g.user


def current_uid():
    u = current_user()
    return u["user_id"] if u else None


def login_required(fn):
    @wraps(fn)
    def wrap(*a, **kw):
        if not current_uid():
            if request.path.startswith("/api/"):
                return err(401, "unauthorized", "로그인이 필요합니다")
            return redirect(url_for("login", next=request.full_path.rstrip("?")))
        return fn(*a, **kw)
    return wrap


def user_public(u):
    return {"user_id": u["user_id"], "username": u["username"], "created_at": iso(u["created_at"]),
            "display_name": u["display_name"] or "", "school": u["school"] or "",
            "grade": int(u["grade"]) if u["grade"] is not None else None,
            "daily_goal_minutes": int(u["daily_goal_minutes"]), "session_minutes": int(u["session_minutes"]),
            "onboarded": bool(u["onboarded"])}


def _body():
    return request.get_json(silent=True) or {}


# ─── 로그인/가입 페이지 (app.py 에서 블루프린트 없이 등록: endpoint 이름 login/register/logout) ──
def login():
    if request.method == "GET":
        if current_uid():
            return redirect(url_for("dashboard"))
        return render_template("login.html")
    b = _body()
    wait = login_blocked()
    if wait:
        return err(429, "too_many_attempts", f"로그인 시도가 너무 많아요. {wait}초 뒤에 다시 시도하세요")
    name = (b.get("username") or "").strip()
    u = db.row(f"SELECT {USER_COLS} FROM users WHERE username = :n", n=name) if name else None
    if not u or not verify_password(u["password_hash"], b.get("password") or ""):
        login_failed()
        return err(401, "invalid_credentials", "아이디 또는 비밀번호가 틀렸습니다")
    login_succeeded()
    session.clear()
    session["user_id"] = u["user_id"]
    session.permanent = bool(b.get("remember"))
    return jsonify({"ok": True, "user": {"user_id": u["user_id"], "username": u["username"]},
                    "redirect": "/dashboard" if u["onboarded"] else "/welcome"})


def register():
    if request.method == "GET":
        if current_uid():
            return redirect(url_for("dashboard"))
        return render_template("register.html")
    b = _body()
    name, pw = (b.get("username") or "").strip(), b.get("password") or ""
    if not USERNAME_RE.fullmatch(name):
        return err(400, "invalid", "아이디는 영문·숫자·_ 4~20자입니다")
    if len(pw) < 8:
        return err(400, "invalid", "비밀번호는 8자 이상이어야 합니다")
    # username 컬럼 collation 이 _ci 라서 대소문자 무시 비교가 된다
    if db.scalar("SELECT COUNT(*) FROM users WHERE username = :n", n=name):
        return err(409, "duplicate", "이미 사용 중인 아이디입니다")
    try:
        _, uid = db.execute("INSERT INTO users (username, password_hash, created_at) VALUES (:n, :h, :t)",
                            n=name, h=hash_password(pw), t=now())
    except Exception as e:  # 동시에 같은 아이디로 가입한 경우 (UNIQUE 위반)
        if "Duplicate" in str(e) or "1062" in str(e):
            return err(409, "duplicate", "이미 사용 중인 아이디입니다")
        raise
    session.clear()
    session["user_id"] = uid
    return jsonify({"ok": True, "redirect": "/welcome"}), 201


def logout():
    session.clear()
    return redirect(url_for("login"))


@bp.get("/api/auth/check")
def api_auth_check():
    name = (request.args.get("username") or "").strip()
    taken = db.scalar("SELECT COUNT(*) FROM users WHERE username = :n", n=name) if name else 1
    return jsonify({"available": bool(name) and not taken})


# ─── /api/me ────────────────────────────────────────────────────────
@bp.get("/api/me")
@login_required
def api_me():
    return jsonify(user_public(current_user()))


@bp.patch("/api/me")
@login_required
def api_me_patch():
    b, sets = _body(), {}
    if "display_name" in b:
        name = (b.get("display_name") or "").strip()
        if len(name) > 20:
            return err(400, "invalid", "이름은 20자 이하로 입력하세요")
        sets["display_name"] = name
    if "school" in b:
        sets["school"] = (b.get("school") or "").strip()[:40]
    if "grade" in b:
        gr = b.get("grade")
        if isinstance(gr, bool) or gr not in (None, "", 1, 2, 3):
            return err(400, "invalid", "학년은 1~3 중에서 선택하세요")
        sets["grade"] = gr or None
    for key, lo, hi, label in (("daily_goal_minutes", 10, 600, "하루 목표"), ("session_minutes", 10, 120, "세션 길이")):
        if key in b:
            try:
                if isinstance(b[key], bool):
                    raise ValueError
                v = int(b[key])
            except (TypeError, ValueError):
                return err(400, "invalid", f"{label}는 숫자로 입력하세요")
            if not lo <= v <= hi:
                return err(400, "invalid", f"{label}는 {lo}~{hi}분 사이로 입력하세요")
            sets[key] = v
    if "onboarded" in b:
        sets["onboarded"] = bool(b["onboarded"])
    uid = current_uid()
    if sets:
        db.execute(f"UPDATE users SET {', '.join(f'{k} = :{k}' for k in sets)} WHERE user_id = :uid", uid=uid, **sets)
    return jsonify({"ok": True, "user": user_public(get_user(uid))})


@bp.delete("/api/me")
@login_required
def api_me_delete():
    u = current_user()
    if not verify_password(u["password_hash"], _body().get("password") or ""):
        return err(403, "wrong_password", "비밀번호가 틀렸습니다")
    uid = u["user_id"]
    import services
    from ml import predict
    paths = [r["model_path"] for r in db.rows("SELECT model_path FROM user_models WHERE user_id = :uid", uid=uid)]
    sids = [r["session_id"] for r in db.rows("SELECT session_id FROM sessions WHERE user_id = :uid", uid=uid)]
    with db.tx() as c:
        # 외래키 ON DELETE CASCADE 로 세션 · EEG 샘플 · 오답노트 · 모델 메타가 같이 지워진다
        db.execute("DELETE FROM eeg_samples WHERE session_id IN (SELECT session_id FROM sessions WHERE user_id = :uid)",
                   conn=c, uid=uid)
        db.execute("DELETE FROM users WHERE user_id = :uid", conn=c, uid=uid)
    services.forget_summary(*sids)
    predict.forget(uid)
    for p in paths:
        full = p if os.path.isabs(p) else os.path.join(config.BASE_DIR, p)
        try:
            os.remove(full)
        except OSError:
            pass
    session.clear()
    return jsonify({"ok": True})


@bp.post("/api/me/password")
@login_required
def api_me_password():
    b, u = _body(), current_user()
    if not verify_password(u["password_hash"], b.get("current_password") or ""):
        return err(403, "wrong_password", "현재 비밀번호가 틀렸습니다")
    if len(b.get("new_password") or "") < 8:
        return err(400, "invalid", "새 비밀번호는 8자 이상이어야 합니다")
    db.execute("UPDATE users SET password_hash = :h WHERE user_id = :uid", h=hash_password(b["new_password"]),
               uid=u["user_id"])
    return jsonify({"ok": True})
