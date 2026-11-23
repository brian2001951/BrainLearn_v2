"""EEG 처리 파이프라인 (BACKEND_GUIDE.md §4).

신호원(Channel) ─패킷─▶ on_packet()
                        ├─ rule 분류
                        ├─ (쓸 만한 모델이 있으면) ML 예측 — 10초 윈도우 + 맥락 피처, 확률 스무딩
                        ├─ 사용자별 5초 안정화 → stableState
                        ├─ stableState 바뀔 때만 코칭 메시지 교체
                        ├─ 기록 중인 세션에 1Hz 저장
                        └─ eeg_data 를 사용자별 room(user:<id>)에만 emit

신호원은 두 종류다.
- 로컬 채널 1개: 이 PC 의 ThinkGear Connector(또는 시뮬레이터). 헤드셋 1대 = PC 1대이므로 진행 중인 세션이
  여러 개면 **가장 최근에 시작한 세션 1개**에만 기록하고, 브리지로 연결되지 않은 모든 사용자에게 보여준다.
- 브리지 채널 (사용자당 1개): 학생 PC 의 eeg/bridge_client.py 가 Socket.IO `eeg_push` 로 밀어 넣는 신호
  (API_CONTRACT §12). 그 사용자의 세션에만 기록하고 그 사용자에게만 보여준다. 서버를 클라우드에 올릴 때 쓴다.
"""
import json
import os
import random
import threading
import time

import config
import db
from extensions import connected_uids, socketio
from ml import predict as ml_predict
from ml.features import WindowStream

BAND_KEYS = ("delta", "theta", "lowAlpha", "highAlpha", "lowBeta", "highBeta", "lowGamma", "highGamma")
BAND_COLS = ("delta", "theta", "low_alpha", "high_alpha", "low_beta", "high_beta", "low_gamma", "high_gamma")
STABLE_FRAMES = 5

COACHING = {
    "focus": ["집중 상태 최고조! 지금이 고난도 문제 도전 타이밍이에요 🔥",
              "뇌파가 활성화되어 있어요. 어려운 내용을 지금 공략하세요!",
              "집중력이 높습니다. 오늘 목표했던 핵심 내용을 지금 학습하세요.",
              "훌륭한 집중 상태예요! 빈칸추론이나 고난도 독해에 도전해보세요.",
              "지금 이 순간이 골든타임입니다. 집중력을 최대한 활용하세요 💪",
              "뇌가 깨어있어요! 새로운 개념이나 어려운 문제를 지금 처리하세요."],
    "relax": ["약간 이완된 상태예요. 중급 문제로 워밍업해봐요.",
              "이완 상태입니다. 가볍게 복습하거나 중간 난이도 문제를 풀어보세요.",
              "집중도가 중간이에요. 단어 암기나 개념 정리에 좋은 타이밍입니다.",
              "부담 없는 자료로 학습 리듬을 유지해보세요.",
              "집중 전환 구간이에요. 잠깐 스트레칭 후 다시 시작해봐요.",
              "이완 상태에서도 기초 내용은 잘 처리돼요. 복습 시간을 가져보세요."],
    "drowsy": ["집중도가 떨어졌어요. 5분 휴식 후 기초 문제부터 시작해요.",
               "졸음이 감지됩니다. 잠깐 자리에서 일어나 환기해보세요 🌬️",
               "뇌파가 피로 신호를 보내고 있어요. 물 한 잔이 도움이 될 수 있어요.",
               "집중력이 많이 저하됐어요. 짧은 휴식을 권장해요.",
               "졸음 상태에서 푼 문제는 오답률이 높아요. 잠깐 쉬고 다시 시작해요!"],
    "unknown": ["헤드셋을 올바르게 착용했는지 확인해주세요.",
                "신호를 잡고 있어요. 잠시만 기다려주세요.",
                "EEG 신호를 분석 중입니다..."],
}
RECOMMEND = {"focus": "hard", "relax": "mid", "drowsy": "easy"}
BRIDGE_LOST_MSG = "브리지 연결이 끊겼어요. 내 PC의 EEG 브리지(bridge_client)가 실행 중인지 확인하세요."
SAMPLE_SQL = ("SELECT ts, attention, meditation, poor_signal, delta, theta, low_alpha, high_alpha, low_beta, high_beta, "
              "low_gamma, high_gamma FROM eeg_samples WHERE session_id = :sid ORDER BY ts")


DEFAULT_TH = {"focus": 65, "drowsy": 40}
TH_DIR = os.path.join(config.BASE_DIR, "models", "rule_thresholds")


def rule_state(attention, poor, th=None):
    """기본 규칙 분류. th = 개인 임계값 {"focus", "drowsy"} (블록 측정으로 만든 값, 없으면 고정값 65/40)"""
    th = th or DEFAULT_TH
    if poor >= 50 or attention == 0:
        return "unknown"
    f, d = th["focus"], th["drowsy"]
    if poor > 25:  # 신호 약함 → 기준 완화
        f, d = f - 10, d - 10
    return "focus" if attention >= f else "relax" if attention >= d else "drowsy"


_th_cache = {}   # uid -> (확인 시각, 파일 mtime, 임계값|None)


def user_thresholds(uid):
    """models/rule_thresholds/<로그인 아이디>.json (ml.block_eval --save-thresholds 가 만든 개인 임계값).
    10초마다 파일 변경을 확인하므로 서버를 다시 켜지 않아도 반영된다. 없거나 읽기 실패면 None(고정 임계값)."""
    if uid is None:
        return None
    now = time.time()
    hit = _th_cache.get(uid)
    if hit and now - hit[0] < 10:
        return hit[2]
    th, mtime = None, None
    try:
        u = db.row("SELECT username FROM users WHERE user_id = :uid", uid=uid)
        path = os.path.join(TH_DIR, f"{u['username']}.json") if u else None
        if path and os.path.exists(path):
            mtime = os.path.getmtime(path)
            if hit and hit[1] == mtime:
                th = hit[2]
            else:
                with open(path, encoding="utf-8") as f:
                    raw = json.load(f)
                fo, dr = int(raw["focus"]), int(raw["drowsy"])
                if 1 <= dr < fo <= 100:
                    th = {"focus": fo, "drowsy": dr}
                    print(f"[EEG] user {uid} 개인 임계값 적용: 집중 ≥ {fo} / 졸음 < {dr}")
    except Exception as e:
        print(f"[EEG] 개인 임계값 읽기 실패 (user {uid}): {e}")
    _th_cache[uid] = (now, mtime, th)
    return th


def _emit(event, data, to):
    """socketio 가 아직 init_app 되지 않았으면(단위 테스트) 조용히 넘어간다"""
    if getattr(socketio, "server", None) is None:
        return
    try:
        socketio.emit(event, data, to=to)
    except Exception as e:  # pragma: no cover
        print(f"[EEG] emit 실패 ({event} → {to}): {e}")


def _clamp(v, lo, hi):
    try:
        v = int(v)
    except (TypeError, ValueError):
        return lo
    return max(lo, min(hi, v))


class Channel:
    """EEG 신호원 1개의 현재 값. uid=None 이면 로컬(TGC/시뮬레이터), 아니면 그 사용자의 브리지."""

    def __init__(self, uid=None):
        self.uid = uid
        self.tick_lock = threading.Lock()   # 같은 채널의 1Hz 처리를 직렬화 (브리지는 패킷마다 새 스레드로 들어온다)
        self.connected = False
        self.poor, self.att, self.med = 200, 0, 0
        self.power = {k: 0 for k in BAND_KEYS}
        self.last_packet = 0.0
        self.last_write = 0.0
        self.recording_sid = None

    def reset(self):
        self.connected = False
        self.poor, self.att, self.med = 200, 0, 0
        self.power = {k: 0 for k in BAND_KEYS}
        self.recording_sid = None

    def apply(self, data):
        """TGC JSON 패킷을 반영한다. 1Hz 처리가 필요하면 True (poorSignalLevel 패킷 또는 헤드셋 꺼짐 status)."""
        self.connected = True
        self.last_packet = time.time()
        if isinstance(data.get("eSense"), dict):
            self.att = _clamp(data["eSense"].get("attention", 0), 0, 100)
            self.med = _clamp(data["eSense"].get("meditation", 0), 0, 100)
        if isinstance(data.get("eegPower"), dict):
            self.power = {k: _clamp(data["eegPower"].get(k, 0), 0, 4294967295) for k in BAND_KEYS}
        if "poorSignalLevel" in data:
            self.poor = _clamp(data["poorSignalLevel"], 0, 200)
        elif str(data.get("status", "")).lower() in ("scanning", "notfound", "idle"):
            self.poor = 200
        else:
            return False
        if self.poor >= 200:
            self.att = self.med = 0
            self.power = {k: 0 for k in BAND_KEYS}
        return True


class Pipeline:
    def __init__(self, source):
        self.source = source            # "tgc" | "simulator" | "none"
        self.lock = threading.RLock()
        self.rng = random.Random()
        self.local = Channel(None)
        self.bridges = {}               # uid -> Channel (브리지로 연결된 사용자)
        self.ctx = {}                   # uid(None=비로그인) -> 안정화 상태
        self.frames = {}                # uid -> 마지막 프레임
        self.base = self._blank("EEG 장비 연결을 기다리는 중입니다.")
        self.rt = {}                    # 기록 중 세션 sid -> 실시간 ML 버퍼
        self._actives = (0.0, [])

    # ─── 하위 호환 속성 (api/model.py, 테스트) ────────────────
    @property
    def connected(self):
        return self.local.connected

    @property
    def poor(self):
        return self.local.poor

    @property
    def att(self):
        return self.local.att

    @property
    def power(self):
        return self.local.power

    @property
    def recording_sid(self):
        return self.local.recording_sid

    # ─── 프레임 ──────────────────────────────────────────────
    @staticmethod
    def _blank(msg):
        return {"connected": False, "poorSignalLevel": 200, "attention": 0, "meditation": 0,
                "eegPower": {k: 0 for k in BAND_KEYS}, "ruleState": "unknown", "mlState": None,
                "stableState": "unknown", "coachingMessage": msg, "recommendation": "easy",
                "sessionId": None, "ts": time.time()}

    def frame_for(self, uid):
        with self.lock:
            f = self.frames.get(uid) if uid else None
            if f is None and uid in self.bridges:
                # 브리지 사용자는 로컬 장비 프레임을 보지 않는다 (아직 첫 패킷이 없거나 브리지가 끊긴 상태)
                return self._blank("브리지가 연결됐어요. 헤드셋 신호를 기다리는 중입니다." if self.bridges[uid].connected
                                   else BRIDGE_LOST_MSG)
            return dict(f or self.base)

    def _stabilize(self, uid, raw):
        c = self.ctx.setdefault(uid, {"cand": None, "n": 0, "stable": "unknown", "msg_state": None,
                                      "msg": COACHING["unknown"][0], "idx": -1})
        if raw == c["cand"]:
            c["n"] += 1
        else:
            c["cand"], c["n"] = raw, 1
        if c["n"] >= STABLE_FRAMES:
            c["stable"] = raw
        stable = c["stable"] if c["stable"] != "unknown" or raw == "unknown" else raw
        if stable != c["msg_state"]:
            msgs = COACHING.get(stable, COACHING["unknown"])
            choices = [i for i in range(len(msgs)) if i != c["idx"]] or [0]
            c["idx"] = self.rng.choice(choices)
            c["msg_state"], c["msg"] = stable, msgs[c["idx"]]
        return stable, c["msg"]

    # ─── 입력: 로컬 (TGC / 시뮬레이터) ──────────────────────
    def on_packet(self, data):
        """TGC JSON 패킷 1개. poorSignalLevel 이 들어 있는 1Hz 패킷마다 한 번 처리한다.
        헤드셋 전원이 꺼지면 TGC 는 {"status": "scanning"|"notfound"|"idle"} 만 보내므로 그것도 '미착용(200)'으로 처리해
        화면이 마지막 값에 멈춰 있지 않게 한다. {"blinkStrength": n} 같은 비주기 패킷은 무시한다."""
        with self.lock:
            tick = self.local.apply(data)
        if tick:
            self._safe_tick(self.local)

    def set_disconnected(self, msg="ThinkGear Connector 연결을 기다리는 중입니다."):
        with self.lock:
            was = self.local.connected
            self.local.reset()
            self.base = self._blank(msg)
            for uid in [u for u in self.frames if u not in self.bridges]:
                self.frames.pop(uid, None)
                self.ctx.pop(uid, None)
            self.ctx.pop(None, None)
        if was:
            print("[EEG] 장비 연결 끊김")
        self._emit_local()

    # ─── 입력: 브리지 (학생 PC → 서버) ───────────────────────
    def bridge_connect(self, uid):
        with self.lock:
            ch = self.bridges.get(uid)
            if ch is None:
                ch = self.bridges[uid] = Channel(uid)
            ch.connected = True          # 소켓은 붙었고 첫 패킷을 기다리는 상태
            self.frames.pop(uid, None)
            self.ctx.pop(uid, None)
        print(f"[EEG] 브리지 연결: user {uid}")
        _emit("eeg_data", self.frame_for(uid), f"user:{uid}")
        return ch

    def bridge_packet(self, uid, data):
        """브리지 패킷. bridge_connect 가 만든 채널만 쓴다 — 토큰 무효화(bridge_forget) 직후 늦게 도착한 패킷이
        채널을 되살리지 않게."""
        with self.lock:
            ch = self.bridges.get(uid)
            if ch is None:
                return
            tick = ch.apply(data) if isinstance(data, dict) else False
        if tick:
            self._safe_tick(ch)

    def bridge_disconnect(self, uid):
        """브리지 소켓이 끊김. 채널은 '끊긴 상태'로 남겨 둔다 — 이 서버가 켜져 있는 동안 그 사용자는 계속 브리지 사용자다
        (로컬 장비 프레임을 보지 않고, 로컬 장비가 그 사용자 세션에 기록하지도 않는다). 토큰을 무효화하면 bridge_forget."""
        with self.lock:
            ch = self.bridges.get(uid)
            if ch:
                ch.reset()
            self.frames[uid] = self._blank(BRIDGE_LOST_MSG)
            self.ctx.pop(uid, None)
        if ch:
            print(f"[EEG] 브리지 연결 끊김: user {uid}")
        _emit("eeg_data", self.frame_for(uid), f"user:{uid}")

    def bridge_forget(self, uid):
        """브리지 사용자 등록 해제 (토큰 무효화). 이후에는 일반(로컬 장비) 사용자로 돌아간다"""
        with self.lock:
            had = self.bridges.pop(uid, None) is not None
            self.frames.pop(uid, None)
            self.ctx.pop(uid, None)
        if had:
            _emit("eeg_data", self.frame_for(uid), f"user:{uid}")

    def bridge_connected(self, uid):
        with self.lock:
            ch = self.bridges.get(uid)
            return bool(ch and ch.connected)

    # ─── 진행 중인 세션 ──────────────────────────────────────
    def actives(self, max_age=3.0):
        t, cached = self._actives
        if time.time() - t < max_age:
            return cached
        try:
            cached = db.rows("SELECT s.session_id, s.user_id, s.started_at, u.session_minutes FROM sessions s "
                             "JOIN users u ON u.user_id = s.user_id WHERE s.ended_at IS NULL "
                             "ORDER BY s.started_at DESC, s.session_id DESC")
            live = {a["session_id"] for a in cached}
            for sid in [k for k in self.rt if k not in live]:
                self.rt.pop(sid, None)
        except Exception as e:
            print(f"[EEG] 진행 중 세션 조회 실패: {e}")
        self._actives = (time.time(), cached)
        return cached

    def invalidate_actives(self):
        self._actives = (0.0, [])

    def _recording_session(self, channel):
        """이 채널이 기록할 세션. 브리지 채널은 그 사용자의 세션, 로컬 채널은 브리지 없는 사용자 중 가장 최근 세션"""
        actives = self.actives()
        if channel.uid is not None:
            return next((a for a in actives if a["user_id"] == channel.uid), None)
        with self.lock:
            bridged = set(self.bridges)
        return next((a for a in actives if a["user_id"] not in bridged), None)

    # ─── 실시간 ML ───────────────────────────────────────────
    def _ml(self, act, sample, rule):
        """기록 중인 세션의 샘플 1개를 넣고, 쓸 만한 개인화 모델이 있으면 상태를 돌려준다 (없거나 불확실하면 None)"""
        sid, uid = act["session_id"], act["user_id"]
        rt = self.rt.get(sid)
        if rt is None:
            # 서버 재시작 · 새로고침 뒤에도 세션 맥락이 이어지도록, 이미 저장된 이 세션의 샘플로 스트림을 채운다
            stream = WindowStream(act["started_at"].timestamp())
            try:
                for x in db.rows(SAMPLE_SQL, sid=sid):
                    stream.push(x)
            except Exception as e:
                print(f"[ML] 세션 {sid} 맥락 복구 실패: {e}")
            rt = self.rt[sid] = {"stream": stream, "smoother": ml_predict.Smoother()}
        rt["stream"].push(sample)
        if rule == "unknown" or not ml_predict.usable(uid):
            return None
        f = rt["stream"].features(sample["ts"])
        if f is None:
            return None
        return rt["smoother"].update(ml_predict.predict_proba(uid, f))

    # ─── 1Hz 처리 ────────────────────────────────────────────
    def _safe_tick(self, channel):
        with channel.tick_lock:
            try:
                self._tick(channel)
            except Exception as e:  # pragma: no cover - 스레드가 죽지 않게
                print(f"[EEG] 처리 오류: {e}")

    def _tick(self, channel):
        now = time.time()
        with self.lock:
            att, med, poor, power = channel.att, channel.med, channel.poor, dict(channel.power)
        rec = self._recording_session(channel)
        th_uid = channel.uid if channel.uid is not None else (rec["user_id"] if rec else None)
        rule = rule_state(att, poor, user_thresholds(th_uid))
        sample = {"ts": now, "attention": att, "meditation": med, "poor_signal": poor,
                  **{c: power[k] for c, k in zip(BAND_COLS, BAND_KEYS)}}
        ml = None
        if rec:
            try:
                ml = self._ml(rec, sample, rule)
            except Exception as e:
                print(f"[ML] 실시간 예측 오류: {e}")
            if now - channel.last_write >= 0.9:
                channel.last_write = now
                try:
                    # 종료·취소된 세션에는 들어가지 않게 ended_at IS NULL 조건으로 넣는다
                    db.execute(
                        "INSERT INTO eeg_samples (session_id, ts, attention, meditation, poor_signal, "
                        + ", ".join(BAND_COLS) + ", rule_label, ml_label) "
                        "SELECT :sid, :ts, :att, :med, :poor, " + ", ".join(f":{c}" for c in BAND_COLS)
                        + ", :rl, :ml FROM sessions WHERE session_id = :sid AND ended_at IS NULL",
                        sid=rec["session_id"], att=att, med=med, poor=poor, rl=rule, ml=ml,
                        **{k: v for k, v in sample.items() if k not in ("attention", "meditation", "poor_signal")})
                except Exception as e:
                    print(f"[DB] EEG 샘플 저장 실패: {e}")
        rec_uid = rec["user_id"] if rec else None

        def make(uid, ml_state):
            stable, msg = self._stabilize(uid, ml_state or rule)
            return {"connected": True, "poorSignalLevel": poor, "attention": att, "meditation": med,
                    "eegPower": {k: power[k] for k in BAND_KEYS}, "ruleState": rule, "mlState": ml_state,
                    "stableState": stable, "coachingMessage": msg,
                    "recommendation": RECOMMEND.get(stable, "easy"),
                    "sessionId": rec["session_id"] if rec and uid == rec_uid else None, "ts": now}

        with self.lock:
            channel.recording_sid = rec["session_id"] if rec else None
            if channel.uid is not None:
                self.frames[channel.uid] = make(channel.uid, ml)
                targets = [channel.uid]
            else:
                self.base = make(None, None)
                bridged = set(self.bridges)
                targets = [u for u in connected_uids() | ({rec_uid} if rec_uid else set()) if u not in bridged]
                for uid in [u for u in self.frames if u not in bridged and u not in targets]:
                    self.frames.pop(uid, None)
                for uid in targets:
                    self.frames[uid] = make(uid, ml if uid == rec_uid else None)
        if channel.uid is not None:
            _emit("eeg_data", self.frame_for(channel.uid), f"user:{channel.uid}")
        else:
            self._emit_local()

    def _emit_local(self):
        with self.lock:
            base, frames, bridged = dict(self.base), dict(self.frames), set(self.bridges)
        _emit("eeg_data", base, "anon")
        for uid in connected_uids():
            if uid not in bridged:
                _emit("eeg_data", frames.get(uid) or base, f"user:{uid}")

    def _emit_all(self):   # 하위 호환
        self._emit_local()


PIPELINE = None


def get():
    return PIPELINE


def init(source):
    global PIPELINE
    PIPELINE = Pipeline(source)
    return PIPELINE
