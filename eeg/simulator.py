"""헤드셋 없이 시연·개발할 때 쓰는 EEG 시뮬레이터 (.env 에 EEG_SOURCE=simulator).

ThinkGear Connector 와 같은 형식의 패킷을 1초마다 만들어 실제 파이프라인(on_packet)에 넣는다.
그래서 저장 · 안정화 · ML 예측 · 소켓 전송은 실제 헤드셋과 완전히 같은 경로를 탄다.
mock_server.py 의 Walker / gen_power 와 같은 신호 모델.
"""
import math
import random
import time

STATES = ("focus", "relax", "drowsy")
STATE_ATT = {"focus": 76, "relax": 53, "drowsy": 29}
STATE_MED = {"focus": 48, "relax": 64, "drowsy": 57}
BASE_POWER = {"delta": 180000, "theta": 52000, "lowAlpha": 16000, "highAlpha": 12000,
              "lowBeta": 11000, "highBeta": 9000, "lowGamma": 4200, "highGamma": 2100}
STATE_POWER = {
    "focus": {"theta": 0.75, "delta": 0.8, "lowBeta": 1.3, "highBeta": 1.45, "lowGamma": 1.2},
    "relax": {"lowAlpha": 1.4, "highAlpha": 1.35, "highBeta": 0.95},
    "drowsy": {"theta": 1.5, "delta": 1.6, "lowAlpha": 1.15, "highBeta": 0.65, "lowBeta": 0.75},
}
MODES = ("auto", "focus", "relax", "drowsy", "noise", "off")


def gen_power(state, rng):
    mult = STATE_POWER.get(state, {})
    return {k: int(v * mult.get(k, 1.0) * math.exp(rng.gauss(0, 0.35))) for k, v in BASE_POWER.items()}


class Walker:
    def __init__(self, rng):
        self.rng, self.att, self.med = rng, 50.0, 50.0

    def step(self, state):
        ta, tm = STATE_ATT.get(state, 50), STATE_MED.get(state, 50)
        self.att += (ta - self.att) * 0.12 + self.rng.gauss(0, 6)
        self.med += (tm - self.med) * 0.1 + self.rng.gauss(0, 5)
        self.att = max(1, min(100, self.att))
        self.med = max(1, min(100, self.med))
        return int(round(self.att)), int(round(self.med))


class Simulator:
    def __init__(self, pipeline):
        self.pipeline = pipeline
        self.mode = "auto"
        self.rng = random.Random()
        self.walker = Walker(self.rng)
        self.auto_state, self.auto_left = "relax", 20

    def set_mode(self, mode):
        self.mode = mode
        self.auto_left = 0

    def packet(self):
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
            return {"poorSignalLevel": 200, "eSense": {"attention": 0, "meditation": 0}}
        return {"poorSignalLevel": poor, "eSense": {"attention": att, "meditation": med},
                "eegPower": gen_power(target, self.rng)}

    def run(self):
        print("[EEG] 시뮬레이터 모드 — 헤드셋 없이 가짜 뇌파를 1초마다 만듭니다")
        while True:
            try:
                if self.mode == "off":
                    self.pipeline.set_disconnected("시뮬레이터가 꺼져 있습니다 (설정 → 개발자 도구)")
                else:
                    self.pipeline.on_packet(self.packet())
            except Exception as e:  # pragma: no cover
                print(f"[SIM] {e}")
            time.sleep(1.0)


def gen_session_samples(start_ts, seconds, mix, poor_rate, rng):
    """시연 기록용 1Hz 샘플 (mock_server.gen_session_samples 와 같은 모델, ml_label 없음)"""
    from eeg.pipeline import rule_state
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
        if poor >= 200:
            att = med = 0
        p = gen_power(state, rng) if poor < 200 else {k: 0 for k in BASE_POWER}
        out.append({"ts": start_ts + t, "attention": att, "meditation": med, "poor_signal": poor,
                    "delta": p["delta"], "theta": p["theta"], "low_alpha": p["lowAlpha"], "high_alpha": p["highAlpha"],
                    "low_beta": p["lowBeta"], "high_beta": p["highBeta"], "low_gamma": p["lowGamma"],
                    "high_gamma": p["highGamma"], "rule_label": rule_state(att, poor), "ml_label": None})
        t += 1
        left -= 1
    return out
