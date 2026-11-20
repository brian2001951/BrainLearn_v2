"""
BrainLearn - Flask 서버 (MySQL + SQLAlchemy + 개인화 ML + 로그인)
"""

from flask import Flask, render_template, jsonify, request, send_from_directory, session, redirect, url_for
from flask_socketio import SocketIO, emit
from functools import wraps
import socket
import json
import threading
import time
import os
from datetime import datetime, timedelta

import db
import personalize

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY') or os.urandom(24).hex()  # 원래는 코드에 고정값이 있었음
app.config['SESSION_PERMANENT'] = False
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')

# ─── TGC 설정 ──────────────────────────────────────────────
TGC_HOST = 'localhost'
TGC_PORT = 13854
TGC_INIT = b'{"enableRawOutput": false, "format": "Json"}'

# ─── EEG 상태 (사용자별 관리) ──────────────────────────────
eeg_state = {
    "connected": False,
    "poorSignalLevel": 200,
    "attention": 0,
    "meditation": 0,
    "eegPower": {
        "delta": 0, "theta": 0,
        "lowAlpha": 0, "highAlpha": 0,
        "lowBeta": 0,  "highBeta": 0,
        "lowGamma": 0, "highGamma": 0
    },
    "status": "scanning",
    "cognitiveState": "unknown",
    "mlState": None,
    "coachingMessage": "",
    "recommendation": "easy",
}

# 활성 세션 (사용자별)
active_sessions = {}  # user_id → {session_id, start_time}

_last_db_write = 0.0


# ─── 로그인 필수 데코레이터 ────────────────────────────────
def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            if request.is_json:
                return jsonify({'ok': False, 'msg': '로그인이 필요합니다'}), 401
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated


def get_current_user_id():
    return session.get('user_id')


# ─── 인지 상태 분류 (rule-based) ───────────────────────────
def classify_state(attention, poor_signal):
    """
    신호 품질을 먼저 확인하고 집중도를 분류.
    - poor_signal > 50: 신호 불량 → unknown (졸음으로 오분류 방지)
    - poor_signal 26~50: 신호 약함 → 집중도 기준을 낮춰서 판단
    - attention이 0이면 아직 데이터 없음 → unknown
    """
    if poor_signal > 50:
        return "unknown"
    if attention == 0:
        return "unknown"

    # 신호 약할 때는 기준 완화
    if poor_signal > 25:
        if attention >= 55:
            return "focus"
        elif attention >= 30:
            return "relax"
        else:
            return "drowsy"

    # 신호 양호
    if attention >= 65:
        return "focus"
    elif attention >= 40:
        return "relax"
    else:
        return "drowsy"


import random

_COACHING_MESSAGES = {
    "focus": [
        "집중 상태 최고조! 지금이 고난도 문제 도전 타이밍이에요 🔥",
        "뇌파가 활성화되어 있어요. 어려운 내용을 지금 공략하세요!",
        "집중력이 높습니다. 오늘 목표했던 핵심 내용을 지금 학습하세요.",
        "훌륭한 집중 상태예요! 빈칸추론이나 고난도 독해에 도전해보세요.",
        "지금 이 순간이 골든타임입니다. 집중력을 최대한 활용하세요 💪",
        "뇌가 깨어있어요! 새로운 개념이나 어려운 문제를 지금 처리하세요.",
    ],
    "relax": [
        "약간 이완된 상태예요. 중급 문제로 워밍업해봐요.",
        "이완 상태입니다. 가볍게 복습하거나 중간 난이도 문제를 풀어보세요.",
        "집중도가 중간이에요. 단어 암기나 개념 정리에 좋은 타이밍입니다.",
        "뇌가 쉬고 싶어해요. 부담 없는 자료로 학습 리듬을 유지해보세요.",
        "집중 전환 구간이에요. 잠깐 스트레칭 후 다시 시작해봐요.",
        "이완 상태에서도 기초 내용은 잘 처리돼요. 복습 시간을 가져보세요.",
    ],
    "drowsy": [
        "집중도가 떨어졌어요. 5분 휴식 후 기초 문제부터 시작해요.",
        "졸음이 감지됩니다. 잠깐 자리에서 일어나 환기해보세요 🌬️",
        "뇌파가 피로 신호를 보내고 있어요. 물 한 잔이 도움이 될 수 있어요.",
        "집중력이 많이 저하됐어요. 억지로 공부하는 건 효율이 낮아요. 짧은 휴식을 권장해요.",
        "지금은 쉬어가는 게 맞아요. 15분 낮잠이 집중력을 크게 회복시킵니다.",
        "졸음 상태에서 푼 문제는 오답률이 높아요. 잠깐 쉬고 다시 시작해요!",
    ],
    "unknown": [
        "EEG 신호를 분석 중입니다...",
        "헤드셋을 올바르게 착용했는지 확인해주세요.",
        "신호를 잡고 있어요. 잠시만 기다려주세요.",
    ],
}

# 마지막으로 보낸 메시지 추적 (같은 메시지 연속 방지)
_last_coaching_msg = {"state": None, "index": -1}

# 상태 안정화 (5초 이상 같은 상태 유지될 때만 변경)
_state_buffer = {"candidate": None, "count": 0, "stable": None}
STATE_STABLE_THRESHOLD = 5

def get_stable_state(raw_state):
    """같은 상태가 5초 이상 지속될 때만 확정 상태로 인정"""
    global _state_buffer
    if raw_state == _state_buffer["candidate"]:
        _state_buffer["count"] += 1
    else:
        _state_buffer["candidate"] = raw_state
        _state_buffer["count"] = 1
    if _state_buffer["count"] >= STATE_STABLE_THRESHOLD:
        _state_buffer["stable"] = raw_state
    return _state_buffer["stable"] or raw_state

def get_coaching_message(state):
    msgs = _COACHING_MESSAGES.get(state, _COACHING_MESSAGES["unknown"])

    # 같은 상태면 다른 메시지 선택
    if _last_coaching_msg["state"] == state:
        last_idx = _last_coaching_msg["index"]
        candidates = [i for i in range(len(msgs)) if i != last_idx]
        idx = random.choice(candidates) if candidates else 0
    else:
        idx = random.randint(0, len(msgs) - 1)

    _last_coaching_msg["state"] = state
    _last_coaching_msg["index"] = idx
    return msgs[idx]


def get_recommendation(state):
    return {"focus": "hard", "relax": "mid", "drowsy": "easy"}.get(state, "easy")


# ─── EEG 리더 스레드 ───────────────────────────────────────
def eeg_reader():
    global eeg_state
    while True:
        try:
            print("[EEG] TGC 연결 시도 중...")
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.connect((TGC_HOST, TGC_PORT))
            sock.send(TGC_INIT)
            eeg_state["connected"] = True
            print("[EEG] TGC 연결 성공!")

            buffer = ""
            while True:
                data = sock.recv(4096).decode('utf-8', errors='ignore')
                if not data:
                    break
                buffer += data
                lines = buffer.split('\r')
                buffer = lines[-1]
                for line in lines[:-1]:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        process_eeg(json.loads(line))
                    except json.JSONDecodeError:
                        pass

        except (ConnectionRefusedError, OSError) as e:
            print(f"[EEG] 연결 실패: {e}. 5초 후 재시도...")
            eeg_state["connected"] = False
            eeg_state["status"]    = "disconnected"
            socketio.emit('eeg_data', eeg_state)
            time.sleep(5)


def process_eeg(data):
    global eeg_state, _last_db_write

    if "poorSignalLevel" in data:
        eeg_state["poorSignalLevel"] = data["poorSignalLevel"]
    if "status" in data:
        eeg_state["status"] = data["status"]
    if "eSense" in data:
        eeg_state["attention"]  = data["eSense"].get("attention", 0)
        eeg_state["meditation"] = data["eSense"].get("meditation", 0)
    if "eegPower" in data:
        eeg_state["eegPower"] = data["eegPower"]

    # rule-based 분류
    rule = classify_state(eeg_state["attention"], eeg_state["poorSignalLevel"])
    eeg_state["cognitiveState"] = rule

    # 활성 세션이 있는 유저에 대해 개인화 ML 예측
    ml_state = None
    for user_id, sess_info in active_sessions.items():
        if sess_info.get('session_id'):
            try:
                ml_state = personalize.predict_state(
                    user_id, eeg_state,
                    session_start_time=sess_info.get('start_time')
                )
            except Exception:
                pass
            break

    eeg_state["mlState"] = ml_state
    raw_final = ml_state or rule
    # 안정화된 상태만 코칭/추천에 반영 (신호 흔들림 방지)
    final_state = get_stable_state(raw_final)
    eeg_state["coachingMessage"] = get_coaching_message(final_state)
    eeg_state["recommendation"]  = get_recommendation(final_state)
    eeg_state["stableState"] = final_state
    eeg_state["connected"] = True

    # 1Hz로 DB 저장 (활성 세션 있을 때)
    now = time.time()
    if (now - _last_db_write) >= 1.0:
        for user_id, sess_info in active_sessions.items():
            if sess_info.get('session_id'):
                try:
                    db.insert_eeg_sample(sess_info['session_id'], eeg_state)
                    _last_db_write = now
                except Exception as e:
                    print(f"[DB] 샘플 저장 실패: {e}")
                break

    socketio.emit('eeg_data', eeg_state)


# ─── 인증 라우트 ───────────────────────────────────────────
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        body = request.get_json() or {}
        user = db.verify_user(body.get('username'), body.get('password'))
        if user:
            session['user_id'] = user['user_id']
            session['username'] = user['username']
            return jsonify({'ok': True, 'username': user['username']})
        return jsonify({'ok': False, 'msg': '아이디 또는 비밀번호가 틀렸습니다'}), 401
    return render_template('login.html')


@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        body = request.get_json() or {}
        uid = db.create_user(body.get('username'), body.get('password'))
        if uid:
            return jsonify({'ok': True})
        return jsonify({'ok': False, 'msg': '이미 사용 중인 아이디입니다'}), 409
    return render_template('register.html')


@app.route('/logout')
def logout():
    user_id = session.get('user_id')
    if user_id and user_id in active_sessions:
        del active_sessions[user_id]
    session.clear()
    return redirect(url_for('login'))


# ─── 페이지 라우트 ─────────────────────────────────────────
@app.route('/')
def index():
    return render_template('index.html')

@app.route('/dashboard')
@login_required
def dashboard():
    return render_template('dashboard.html')

@app.route('/session')
@login_required
def session_page():
    return render_template('session.html')

@app.route('/report')
@login_required
def report():
    return render_template('report.html')

@app.route('/analysis')
@login_required
def analysis():
    return render_template('analysis.html')

@app.route('/coaching')
@login_required
def coaching():
    return render_template('coaching.html')

@app.route('/grade')
@login_required
def grade():
    return render_template('grade.html')

@app.route('/wrongnote')
@login_required
def wrongnote():
    return render_template('wrongnote.html')


# ─── 대시보드 코칭 메시지 API (세션 종료 상태 전용) ───────
@app.route('/api/coaching/summary')
@login_required
def api_coaching_summary():
    """세션 종료 상태일 때 직전 세션 기반 코칭 메시지 반환"""
    user_id = session.get('user_id')
    recent = db.get_recent_sessions(user_id, limit=1)

    if not recent:
        return jsonify({
            'message': '첫 학습을 시작해보세요! 🧠 뇌파 데이터가 쌓일수록 더 정확한 코칭이 가능합니다.',
            'state': 'none',
            'rating': None,
        })

    last = recent[0]
    rating = last.get('self_rating')
    summary = db.get_session_summary(last['session_id'])
    by_state = summary.get('by_state', {})
    focus_ratio = by_state.get('focus', {}).get('ratio', 0)
    drowsy_ratio = by_state.get('drowsy', {}).get('ratio', 0)
    duration_min = round(last.get('duration_seconds', 0) / 60)

    if rating == 'good' and focus_ratio >= 60:
        msg = f'직전 세션 집중도 {focus_ratio}%로 매우 우수했어요! 오늘도 고난도 자료에 도전해보세요. 🔥'
    elif rating == 'good':
        msg = f'직전 세션 {duration_min}분 동안 양호하게 학습했어요. 꾸준히 이어나가세요! 👍'
    elif rating == 'soso' and drowsy_ratio >= 30:
        msg = f'직전 세션에서 졸음이 {drowsy_ratio}% 감지됐어요. 오늘은 컨디션 관리 후 시작해보세요. ☕'
    elif rating == 'soso':
        msg = f'직전 세션 보통이었네요. 오늘은 중급 자료로 집중력을 끌어올려봐요. 📖'
    elif rating == 'bad':
        msg = f'직전 세션 집중이 어려웠군요. 충분한 휴식 후 기초 자료부터 가볍게 시작해요. 💤'
    else:
        msg = '학습을 시작할 준비가 됐나요? 뇌파 헤드셋을 착용하고 시작해보세요! 🧠'

    return jsonify({
        'message': msg,
        'state': rating or 'none',
        'focus_ratio': focus_ratio,
        'duration_min': duration_min,
        'session_id': last['session_id'],
    })


# ─── 현재 유저 정보 API ────────────────────────────────────
@app.route('/api/me')
@login_required
def api_me():
    return jsonify({
        'user_id': session.get('user_id'),
        'username': session.get('username'),
    })


# ─── EEG 상태 API ──────────────────────────────────────────
@app.route('/api/eeg')
def api_eeg():
    return jsonify(eeg_state)


# ─── 자료 API ──────────────────────────────────────────────
@app.route('/api/materials')
@login_required
def api_materials():
    items = db.list_materials(
        school=request.args.get('school'),
        grade=request.args.get('grade', type=int),
        subject=request.args.get('subject'),
        unit=request.args.get('unit'),
        category=request.args.get('category'),
    )
    return jsonify(items)


@app.route('/api/materials/<int:material_id>')
@login_required
def api_material_detail(material_id):
    m = db.get_material(material_id)
    if not m:
        return jsonify({"error": "not found"}), 404
    return jsonify(m)


@app.route('/api/materials/recommend')
@login_required
def api_materials_recommend():
    """
    스마트 학습자료 추천
    - 세션 종료 상태: 직전 세션 결과(자가평가 + 집중도) 기반 고정 추천
    - 세션 진행 중: EEG 실시간 상태 기반 추천
    우선순위: 오답노트 > 직전세션/EEG 기반 난이도 > 최근학습 제외
    """
    user_id = session.get('user_id')
    is_active = user_id in active_sessions and active_sessions[user_id].get('session_id')

    reason_prefix = None
    rec = 'mid'  # 기본값
    
    # [수정된 부분] 초기값 설정: 세션 대기 상태일 때 발생하는 UnboundLocalError 방지
    hour_att = None

    if not is_active:
        # ── 세션 종료 상태: 직전 세션 결과 기반 ──────────────
        recent = db.get_recent_sessions(user_id, limit=1)
        if recent:
            last = recent[0]
            last_rating = last.get('self_rating')
            last_summary = db.get_session_summary(last['session_id'])
            by_state = last_summary.get('by_state', {})
            focus_ratio = by_state.get('focus', {}).get('ratio', 0)
            avg_att = by_state.get('focus', {}).get('avg_attention', 0)

            if last_rating == 'good' and focus_ratio >= 50:
                rec = 'hard'
                reason_prefix = f'직전 세션 집중도 우수 ({focus_ratio}%) — 고난도 도전!'
            elif last_rating == 'good':
                rec = 'mid'
                reason_prefix = f'직전 세션 양호 — 중급 자료 추천'
            elif last_rating == 'soso':
                rec = 'mid'
                reason_prefix = f'직전 세션 보통 — 중급으로 꾸준히'
            elif last_rating == 'bad':
                rec = 'easy'
                reason_prefix = f'직전 세션 집중도 낮음 — 기초부터 다시'
            else:
                rec = 'mid'
                reason_prefix = '직전 세션 기반 추천'
        else:
            rec = 'easy'
            reason_prefix = '첫 학습 — 기초부터 시작해요'
        final_state = 'unknown'
    else:
        # ── 세션 진행 중: EEG 실시간 상태 기반 ───────────────
        final_state = eeg_state.get("stableState") or eeg_state.get("mlState") or eeg_state.get("cognitiveState", "unknown")
        hourly = db.get_hourly_pattern(user_id)
        current_hour = datetime.now().hour
        hour_att = next((h['avg_attention'] for h in hourly if h['hour'] == current_hour), None)

        if hour_att is not None and final_state != 'unknown':
            if hour_att >= 70:
                rec = {'focus':'hard','relax':'hard','drowsy':'mid'}.get(final_state,'mid')
                reason_prefix = f'{current_hour}시대 집중도 높음 ({round(hour_att)}%)'
            elif hour_att < 45:
                rec = {'focus':'mid','relax':'easy','drowsy':'easy'}.get(final_state,'easy')
                reason_prefix = f'{current_hour}시대 집중도 낮은 편'
            else:
                rec = get_recommendation(final_state)
        else:
            rec = get_recommendation(final_state)

    diff_map = {"easy": [1], "mid": [2, 3], "hard": [4]}
    diffs = diff_map.get(rec, [1, 2])

    # 최근 학습한 자료 ID 목록 (최근 5회 세션)
    recent_sessions = db.get_recent_sessions(user_id, limit=5)
    recent_material_ids = set(
        s['material_id'] for s in recent_sessions
        if s.get('material_id')
    )

    # 오답노트 자료 ID 목록
    wrongnotes = db.get_wrongnote(user_id)
    wrong_material_ids = set(
        w['material_id'] for w in wrongnotes
        if w.get('material_id')
    )

    # 추천 자료 구성
    result = []

    # 1순위: 오답노트에 있는 자료 (난이도 무관)
    if wrong_material_ids:
        wrong_items = db.list_materials_by_ids(list(wrong_material_ids), limit=2)
        for item in wrong_items:
            item['recommend_reason'] = '⚠️ 오답 복습 필요'
            item['recommend_priority'] = 'wrong'
            result.append(item)

    # 2순위: EEG 상태 기반 난이도 자료 (최근 학습 제외)
    state_items = db.list_materials_by_difficulty(diffs, limit=10)
    for item in state_items:
        if len(result) >= 5:
            break
        if item['material_id'] in [r['material_id'] for r in result]:
            continue  # 이미 추가됨
        # 최근 학습 자료면 낮은 우선순위로
        if item['material_id'] in recent_material_ids:
            item['recommend_reason'] = '🔄 최근 학습 자료'
        else:
            state_msg = {
                'focus': '🔥 집중 최고조, 고난도 도전',
                'relax': '📖 이완 상태, 중급 워밍업',
                'drowsy': '😴 기초부터 차근차근',
                'unknown': '📚 추천 자료',
            }
            reason = reason_prefix or state_msg.get(final_state, '📚 추천 자료')
            item['recommend_reason'] = reason
        item['recommend_priority'] = 'state'
        result.append(item)

    # 그래도 부족하면 최근 학습 자료라도 채움
    if len(result) < 3:
        for item in state_items:
            if len(result) >= 5:
                break
            if item['material_id'] not in [r['material_id'] for r in result]:
                item['recommend_reason'] = '🔄 복습 추천'
                item['recommend_priority'] = 'fallback'
                result.append(item)

    return jsonify({
        "state": final_state,
        "recommendation": rec,
        "hour_attention": round(hour_att) if hour_att else None,
        "materials": result[:5]
    })


@app.route('/materials/file/<int:material_id>')
@login_required
def serve_material_file(material_id):
    m = db.get_material(material_id)
    if not m:
        return "Not found", 404
    rel = m['file_path']
    folder, filename = os.path.split(os.path.join(os.getcwd(), rel))
    return send_from_directory(folder, filename)


# ─── 세션 API ──────────────────────────────────────────────
@app.route('/api/session/start', methods=['POST'])
@login_required
def api_session_start():
    body = request.get_json() or {}
    material_id = body.get('material_id')
    user_id = session.get('user_id')

    sid = db.start_session(user_id, material_id)
    active_sessions[user_id] = {
        'session_id': sid,
        'start_time': time.time()
    }
    print(f"[SESSION] 시작 sid={sid}, material={material_id}, user={user_id}")
    return jsonify({"session_id": sid})


@app.route('/api/session/end', methods=['POST'])
@login_required
def api_session_end():
    body = request.get_json() or {}
    rating = body.get('self_rating')
    notes  = body.get('notes')
    user_id = session.get('user_id')

    sess_info = active_sessions.get(user_id)

    # active_sessions에 없으면 (서버 재시작 등) DB에서 미종료 세션 찾기
    if not sess_info or not sess_info.get('session_id'):
        sid = db.get_latest_open_session(user_id)
        if not sid:
            return jsonify({"error": "활성 세션이 없습니다"}), 400
        print(f"[SESSION] active_sessions 없음 → DB에서 복구 sid={sid}")
    else:
        sid = sess_info['session_id']

    db.end_session(sid, rating, notes)
    n_labeled = db.map_rating_to_labels(sid, rating)

    # 활성 세션 제거
    active_sessions.pop(user_id, None)
    print(f"[SESSION] 종료 sid={sid}, rating={rating}, labeled={n_labeled}")

    def _retrain():
        try:
            acc = personalize.retrain_user_model(user_id)
            if acc is not None:
                socketio.emit('model_updated', {'accuracy': acc, 'user_id': user_id})
        except Exception as e:
            print(f"[ML] 재학습 실패: {e}")

    threading.Thread(target=_retrain, daemon=True).start()
    return jsonify({"ok": True, "session_id": sid, "labeled_samples": n_labeled})


@app.route('/api/session/active')
@login_required
def api_session_active():
    """현재 활성 세션 정보"""
    user_id = session.get('user_id')
    sess_info = active_sessions.get(user_id)
    if sess_info and sess_info.get('session_id'):
        elapsed = int(time.time() - sess_info.get('start_time', time.time()))
        return jsonify({
            "active": True,
            "session_id": sess_info['session_id'],
            "elapsed_seconds": elapsed
        })
    return jsonify({"active": False})


@app.route('/api/session/<int:session_id>/summary')
@login_required
def api_session_summary(session_id):
    return jsonify(db.get_session_summary(session_id))


@app.route('/api/session/<int:session_id>/samples')
@login_required
def api_session_samples(session_id):
    rows = db.get_session_samples(session_id, limit=300)
    return jsonify(rows)


@app.route('/api/sessions/recent')
@login_required
def api_sessions_recent():
    """최근 세션 목록"""
    user_id = session.get('user_id')
    limit = request.args.get('limit', 10, type=int)
    rows = db.get_recent_sessions(user_id, limit=limit)
    return jsonify(rows)


# ─── 대시보드 통계 API ─────────────────────────────────────
@app.route('/api/dashboard/stats')
@login_required
def api_dashboard_stats():
    """대시보드용 통합 통계"""
    user_id = session.get('user_id')
    stats = db.get_dashboard_stats(user_id)
    return jsonify(stats)


@app.route('/api/dashboard/timeline')
@login_required
def api_dashboard_timeline():
    """오늘 집중도 타임라인 (최근 세션 샘플)"""
    user_id = session.get('user_id')
    data = db.get_today_timeline(user_id)
    return jsonify(data)


# ─── 오답노트 API ──────────────────────────────────────────
@app.route('/api/wrongnote')
@login_required
def api_wrongnote():
    user_id = session.get('user_id')
    items = db.get_wrongnote(user_id)
    return jsonify(items)


@app.route('/api/wrongnote', methods=['POST'])
@login_required
def api_wrongnote_add():
    """오답 추가"""
    user_id = session.get('user_id')
    body = request.get_json() or {}
    wid = db.add_wrongnote(
        user_id=user_id,
        material_id=body.get('material_id'),
        question_num=body.get('question_num'),
        eeg_state_at_wrong=body.get('eeg_state'),
        attention_at_wrong=body.get('attention', 0),
        note=body.get('note', '')
    )
    return jsonify({"ok": True, "wrongnote_id": wid})


@app.route('/api/wrongnote/<int:wid>/resolve', methods=['POST'])
@login_required
def api_wrongnote_resolve(wid):
    """오답 해결 처리"""
    db.resolve_wrongnote(wid)
    return jsonify({"ok": True})


# ─── 모델 정보 API ─────────────────────────────────────────
@app.route('/api/model/info')
@login_required
def api_model_info():
    user_id = session.get('user_id')
    meta = db.get_active_model(user_id)
    importance = personalize.feature_importance(user_id)
    return jsonify({
        "active":     meta,
        "importance": importance,
    })


# ─── 분석 API ──────────────────────────────────────────────
@app.route('/api/analysis/weekly')
@login_required
def api_analysis_weekly():
    """주간 집중도 분석"""
    user_id = session.get('user_id')
    data = db.get_weekly_analysis(user_id)
    return jsonify(data)


@app.route('/api/analysis/pattern')
@login_required
def api_analysis_pattern():
    """시간대별 집중도 패턴"""
    user_id = session.get('user_id')
    data = db.get_hourly_pattern(user_id)
    return jsonify(data)


# ─── SocketIO ──────────────────────────────────────────────
@socketio.on('connect')
def on_connect():
    print("[WS] 클라이언트 연결됨")
    emit('eeg_data', eeg_state)


@socketio.on('disconnect')
def on_disconnect():
    print("[WS] 클라이언트 연결 끊김")


# ─── 실행 ──────────────────────────────────────────────────
if __name__ == '__main__':
    db.init_db()

    eeg_thread = threading.Thread(target=eeg_reader, daemon=True)
    eeg_thread.start()

    print("=" * 50)
    print("  BrainLearn Flask 서버 시작 (MySQL)")
    print("  http://localhost:5000")
    print("=" * 50)
    socketio.run(app, host='0.0.0.0', port=5000, debug=False, allow_unsafe_werkzeug=True)