"""
BrainLearn 실제 백엔드
=====================
API_CONTRACT.md 를 MySQL + 실제 EEG(ThinkGear Connector) + LightGBM 개인화 모델로 구현한다.
프론트엔드(templates/, static/)는 목 서버와 똑같이 그대로 쓴다.

실행:
    1) .env 작성 (.env.example 복사 → DB 비밀번호 입력)
    2) pip install -r requirements-backend.txt
    3) python app.py                      # http://localhost:5000
       python app.py --simulator          # 헤드셋 없이 가짜 뇌파로 시연 (.env 의 EEG_SOURCE 보다 우선)

검사:
    python backend_handoff/contract_test.py --base http://localhost:5000
"""
import argparse
import os
import sys
import threading
import time
from datetime import timedelta

from flask import Flask, render_template, request
from flask_socketio import join_room
from werkzeug.exceptions import HTTPException

import config

# Windows 레지스트리에 .js 형식이 잘못 등록된 PC에서 .js 가 text/plain 으로 내려가 브라우저가 실행을 거부하는 문제 방지
import mimetypes
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("font/woff2", ".woff2")


def create_app():
    import db
    from api import analytics, device, materials, model, sessions, wrongnote
    from auth import bp as auth_bp, current_uid, login, login_required, logout, register
    from services import err

    app = Flask(__name__)
    app.config.update(SECRET_KEY=config.SECRET_KEY, JSON_AS_ASCII=False,
                      PERMANENT_SESSION_LIFETIME=timedelta(days=14),
                      SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                      SESSION_COOKIE_SECURE=config.COOKIE_SECURE,
                      MAX_CONTENT_LENGTH=2 * 1024 * 1024)
    app.json.ensure_ascii = False
    app.json.sort_keys = False

    if db.engine is None:
        db.init_engine()

    if config.TRUST_PROXY:
        # nginx/ALB 등 리버스 프록시 뒤에서 실행할 때: X-Forwarded-For 의 실제 클라이언트 IP 를 쓴다
        # (로그인 시도 제한의 IP 키가 프록시 IP 하나로 묶여 전체가 잠기는 것을 막는다)
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=config.TRUST_PROXY, x_proto=1, x_host=1)

    @app.after_request
    def security_headers(resp):
        # 같은 출처의 PDF iframe 은 허용되고, 다른 사이트가 이 화면을 끼워 넣는 것만 막는다
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        if request.path.startswith("/api/"):
            resp.headers.setdefault("Cache-Control", "no-store")
        return resp

    # ─── 페이지 (endpoint 이름은 템플릿의 url_for 와 똑같이 — 블루프린트 없이 app 에 직접) ───
    app.add_url_rule("/login", "login", login, methods=["GET", "POST"])
    app.add_url_rule("/register", "register", register, methods=["GET", "POST"])
    app.add_url_rule("/logout", "logout", logout)

    @app.route("/")
    def index():
        return render_template("index.html", logged_in=bool(current_uid()))

    @app.route("/help")
    def help_page():
        return render_template("help.html", logged_in=bool(current_uid()))

    def page(template):
        @login_required
        def view():
            return render_template(template)
        view.__name__ = f"page_{template.split('.')[0]}"
        return view

    for url, endpoint, tpl in (("/dashboard", "dashboard", "dashboard.html"), ("/session", "session_page", "session.html"),
                               ("/report", "report", "report.html"), ("/materials", "materials", "materials.html"),
                               ("/history", "history", "history.html"), ("/wrongnote", "wrongnote", "wrongnote.html"),
                               ("/grade", "grade", "grade.html"), ("/analysis", "analysis", "analysis.html"),
                               ("/coaching", "coaching", "coaching.html"), ("/settings", "settings", "settings.html"),
                               ("/welcome", "welcome", "welcome.html")):
        app.add_url_rule(url, endpoint, page(tpl))

    # ─── API ───
    for bp in (auth_bp, materials.bp, sessions.bp, wrongnote.bp, analytics.bp, model.bp, device.bp):
        app.register_blueprint(bp)

    # ─── 에러: /api/* 는 항상 JSON {"ok": false, "error", "msg"} ───
    MESSAGES = {400: ("bad_request", "요청 형식이 올바르지 않습니다"), 401: ("unauthorized", "로그인이 필요합니다"),
                403: ("forbidden", "권한이 없습니다"), 404: ("not_found", "요청한 항목을 찾을 수 없습니다"),
                405: ("method_not_allowed", "지원하지 않는 요청 방식입니다"),
                413: ("too_large", "요청이 너무 큽니다"), 429: ("too_many_requests", "요청이 너무 많아요. 잠시 후 다시 시도하세요"),
                500: ("server_error", "서버 오류가 발생했습니다. 잠시 후 다시 시도하세요")}

    def wants_json():
        return request.path.startswith("/api/") or request.is_json

    @app.errorhandler(HTTPException)
    def http_error(e):
        code = e.code or 500
        if wants_json():
            ec, msg = MESSAGES.get(code, ("error", e.description or "요청을 처리할 수 없습니다"))
            return err(code, ec, msg)
        msg = "페이지를 찾을 수 없습니다" if code == 404 else MESSAGES.get(code, ("", "요청을 처리할 수 없습니다"))[1]
        return render_template("error.html", code=code, message=msg), code

    @app.errorhandler(Exception)
    def server_error(e):
        import traceback
        traceback.print_exc()
        if wants_json():
            return err(500, "server_error", MESSAGES[500][1])
        return render_template("error.html", code=500, message="서버 오류가 발생했습니다"), 500

    return app


def init_realtime(app, source):
    """Socket.IO + EEG 입력 스레드"""
    from flask import session as flask_session

    import time

    from api import device as device_api
    from api import model as model_api
    from eeg import pipeline as eeg_pipeline
    from extensions import BRIDGES, CLIENTS, CLIENTS_LOCK, socketio

    socketio.init_app(app, async_mode="threading", cors_allowed_origins=None)
    pipe = eeg_pipeline.init(source)

    def bridge_token(auth):
        """브리지 클라이언트의 토큰: connect 의 auth 페이로드 {"token": ...} 또는 Authorization: Bearer 헤더.
        (쿼리스트링은 프록시·접속 로그에 남으므로 받지 않는다)"""
        tok = (auth or {}).get("token") if isinstance(auth, dict) else None
        if not tok:
            hdr = request.headers.get("Authorization", "")
            if hdr.lower().startswith("bearer "):
                tok = hdr[7:]
        return tok.strip() if isinstance(tok, str) and tok.strip() else None

    @socketio.on("connect")
    def on_connect(auth=None):
        import auth as auth_mod
        token = bridge_token(auth)
        if token:
            # 브리지 클라이언트 (학생 PC) — 쿠키 대신 기기 토큰으로 인증
            uid = device_api.user_for_token(token)
            if not uid:
                print("[브리지] 잘못된 토큰으로 연결 시도 — 거부")
                return False
            with CLIENTS_LOCK:
                BRIDGES[request.sid] = {"uid": uid, "token": token, "touched": 0.0}
            join_room(f"bridge:{uid}")
            pipe.bridge_connect(uid)
            device_api.touch(token)
            socketio.emit("bridge_ack", {"ok": True, "user_id": uid}, to=request.sid)
            return None
        uid = flask_session.get("user_id")
        if uid and not auth_mod.get_user(uid):
            uid = None
        with CLIENTS_LOCK:
            CLIENTS[request.sid] = uid
        join_room(f"user:{uid}" if uid else "anon")
        socketio.emit("eeg_data", pipe.frame_for(uid), to=request.sid)

    @socketio.on("eeg_push")
    def on_eeg_push(data):
        with CLIENTS_LOCK:
            b = BRIDGES.get(request.sid)
        if not b:
            return {"ok": False, "error": "unauthorized"}
        pipe.bridge_packet(b["uid"], data)
        if time.time() - b["touched"] > 60:
            b["touched"] = time.time()
            device_api.touch(b["token"])
        return {"ok": True}

    @socketio.on("disconnect")
    def on_disconnect(*_):
        with CLIENTS_LOCK:
            CLIENTS.pop(request.sid, None)
            b = BRIDGES.pop(request.sid, None)
            still = any(x["uid"] == b["uid"] for x in BRIDGES.values()) if b else True
        if b and not still:
            pipe.bridge_disconnect(b["uid"])

    if source == "simulator":
        from eeg.simulator import Simulator
        sim = Simulator(pipe)
        model_api.SIMULATOR = sim
        threading.Thread(target=sim.run, daemon=True, name="eeg-simulator").start()
    elif source == "none":
        pipe.set_disconnected("이 서버에는 헤드셋이 직접 연결되지 않아요. 내 PC에서 EEG 브리지(bridge_client)를 실행하세요.")
    else:
        from eeg import reader
        pipe.set_disconnected()
        threading.Thread(target=reader.run, args=(pipe, config.TGC_HOST, config.TGC_PORT), daemon=True,
                         name="eeg-reader").start()
    threading.Thread(target=housekeeping, args=(pipe,), daemon=True, name="housekeeping").start()
    return socketio


def housekeeping(pipe, interval=60):
    """주기 작업: 잊힌 진행 중 세션 자동 종료 (SESSION_MAX_HOURS)"""
    import time

    from services import close_stale_sessions
    while True:
        try:
            closed = close_stale_sessions()
            if closed:
                print(f"[세션] {len(closed)}개 세션을 자동 종료했습니다 (시작 후 {config.SESSION_MAX_HOURS:g}시간 초과): {closed}")
                pipe.invalidate_actives()
        except Exception as e:  # pragma: no cover
            print(f"[세션] 자동 종료 점검 실패: {e}")
        time.sleep(interval)


def check_db():
    import db
    if not config.DB_URL:
        print("\n[설정 오류] DB_URL 이 없습니다.")
        print("  .env.example 을 .env 로 복사하고 DB_URL 에 MySQL 비밀번호를 넣으세요. (backend_handoff/DB_SETUP.md)\n")
        return False
    db.init_engine()
    try:
        n_mat = db.scalar("SELECT COUNT(*) FROM materials")
        n_user = db.scalar("SELECT COUNT(*) FROM users")
        n_sess = db.scalar("SELECT COUNT(*) FROM sessions")
    except Exception as e:
        msg = str(e).split("\n")[0]
        print(f"\n[DB 연결 실패] {msg}")
        if "Access denied" in msg:
            print("  → .env 의 DB_URL 아이디/비밀번호를 확인하세요.")
        elif "Unknown database" in msg or "doesn't exist" in msg:
            print("  → backend_handoff/schema.sql 을 먼저 실행하세요. (DB_SETUP.md 2단계)")
        elif "Can't connect" in msg or "Connection refused" in msg:
            print("  → MySQL 서버가 켜져 있는지 확인하세요. (서비스: MySQL80)")
        print()
        return False
    if not n_mat:
        print("[주의] 학습 자료가 0개입니다. backend_handoff/seed_materials.sql 을 실행하세요.")
    try:
        for table, column in db.ensure_schema():
            print(f"[DB] 스키마 보정: {table}.{column} 컬럼을 추가했습니다")
    except Exception as e:
        print(f"[DB] 스키마 보정 실패 (계속 진행): {str(e).splitlines()[0]}")
    return n_mat, n_user, n_sess


def open_browser_when_ready(port, timeout=90):
    """서버가 실제로 포트를 열면 브라우저를 띄운다 (run_backend.bat 의 --open).
    미리 띄우면 '연결을 거부했습니다' 화면이 떠서 혼란스럽기 때문"""
    import socket
    import webbrowser
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                break
        except OSError:
            time.sleep(0.5)
    else:
        return
    try:
        webbrowser.open(f"http://localhost:{port}")
    except Exception:
        pass


def main():
    ap = argparse.ArgumentParser(description="BrainLearn backend")
    ap.add_argument("--simulator", action="store_true", help="헤드셋 없이 EEG 시뮬레이터로 실행")
    ap.add_argument("--port", type=int, default=config.PORT)
    ap.add_argument("--open", action="store_true", help="서버가 뜨면 브라우저를 자동으로 연다")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass

    counts = check_db()
    if not counts:
        sys.exit(1)
    os.makedirs(config.MODEL_DIR, exist_ok=True)
    source = "simulator" if args.simulator else config.EEG_SOURCE
    config.EEG_SOURCE = source
    app = create_app()
    socketio = init_realtime(app, source)

    print("=" * 62)
    print(f"  BrainLearn 백엔드 v{config.VERSION}  ->  http://localhost:{args.port}")
    print(f"  DB: 자료 {counts[0]}개 · 계정 {counts[1]}개 · 세션 {counts[2]}개")
    eeg_desc = {"simulator": "시뮬레이터 (헤드셋 없이 시연)",
                "none": "서버 직접 연결 없음 — 학생 PC 의 EEG 브리지(eeg/bridge_client.py)로 수신"}
    print(f"  EEG: {eeg_desc.get(source, f'ThinkGear Connector {config.TGC_HOST}:{config.TGC_PORT}')}")
    if config.SECRET_KEY_GENERATED:
        print("  [주의] .env 에 SECRET_KEY 가 없어 임시 키를 씁니다 — 서버를 껐다 켜면 다시 로그인해야 해요")
    print("=" * 62)
    if args.open:
        threading.Thread(target=open_browser_when_ready, args=(args.port,), daemon=True).start()
    socketio.run(app, host="0.0.0.0", port=args.port, debug=False, allow_unsafe_werkzeug=True)


if __name__ == "__main__":
    main()
