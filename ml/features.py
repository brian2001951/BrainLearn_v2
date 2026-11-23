"""개인화 모델 피처 (BACKEND_GUIDE.md §5-1).

학습(train.py)과 실시간 예측(eeg/pipeline.py)이 **이 파일의 같은 WindowStream** 을 쓴다.
그래서 학습 때 본 피처와 실시간에 계산하는 피처가 어긋날 수 없다.

설계 (v2)
- 10초 윈도우(유효 샘플 7개 이상), 학습은 5초 간격 슬라이딩
- 현재 윈도우 값 + **최근 1분 맥락**(직전 60초 대비 변화) + **세션 누적 맥락**(세션 시작 후 지금까지 평균 대비 변화)
  → 모두 *인과적*(지나간 샘플만 사용)이라 실시간에서도 첫 윈도우부터 바로 계산된다.
- 예전(v1)의 "세션 처음 60초 기준선 정규화"는 세션을 한 상태로 시작하면 그 뒤가 전부 어긋나는 문제가 있어 뺐다.
  트리 모델은 사용자별로 따로 학습하므로 상수 평행이동 정규화는 어차피 의미가 없고, 세션 간 차이는 맥락 피처가 담당한다.
- 밴드파워는 절대값 대신 log 비율·상대파워만 쓴다 (착용 상태·세션마다 절대값이 크게 달라서).
- 경과 시간·신호 품질(elapsed_min, poor_mean, valid_ratio)은 계산은 하지만 **모델 입력에서는 뺐다**.
  세션이 몇 개 안 될 때는 "몇 번째 세션인지"를 알아맞히는 지문(fingerprint) 역할을 해서 일반화를 해친다
  (v1 에서 session_progress 가 중요도 1위였던 이유). 리포트·디버깅용으로만 남긴다.

유효 샘플: poor_signal < 50 AND attention > 0
"""
import math
from collections import deque

import numpy as np

WINDOW_SEC = 10          # 현재 윈도우 길이
STEP_SEC = 5             # 학습용 슬라이딩 간격
MIN_VALID = 7            # 윈도우 안 유효 샘플 최소 개수
CONTEXT_SEC = 60         # 최근 맥락 길이 (현재 윈도우 직전 60초)
MIN_CONTEXT = 10         # 맥락 피처를 쓰기 위한 최소 유효 샘플 수 (부족하면 변화량 0)
MAX_ELAPSED_MIN = 120.0
FEATURE_VERSION = 2

BANDS = ("delta", "theta", "low_alpha", "high_alpha", "low_beta", "high_beta", "low_gamma", "high_gamma")

FEATURES = [
    # 현재 윈도우 (10초)
    "attention_mean", "attention_std", "attention_slope",
    "meditation_mean", "meditation_std",
    "theta_beta_ratio", "engagement", "alpha_theta_ratio",
    "alpha_rel", "beta_rel", "high_beta_rel", "theta_rel", "delta_rel", "gamma_rel",
    # 최근 1분 맥락 대비 변화
    "attention_ctx_delta", "tbr_ctx_delta", "engagement_ctx_delta",
    # 세션 누적 대비 변화
    "attention_run_delta", "tbr_run_delta",
]
# 계산은 되지만 모델 입력이 아닌 보조 값 (리포트·디버깅용)
EXTRA_FEATURES = ["elapsed_min", "poor_mean", "valid_ratio"]
FEATURE_LABELS = {
    "attention_mean": "집중지수 평균", "attention_std": "집중지수 변동", "attention_slope": "집중지수 추세",
    "meditation_mean": "안정지수 평균", "meditation_std": "안정지수 변동",
    "theta_beta_ratio": "θ/β 비율", "engagement": "참여지수 β/(α+θ)", "alpha_theta_ratio": "α/θ 비율",
    "alpha_rel": "α 상대파워", "beta_rel": "β 상대파워", "high_beta_rel": "고β 상대파워",
    "theta_rel": "θ 상대파워", "delta_rel": "δ 상대파워", "gamma_rel": "γ 상대파워",
    "attention_ctx_delta": "집중지수 변화(1분)", "tbr_ctx_delta": "θ/β 변화(1분)", "engagement_ctx_delta": "참여지수 변화(1분)",
    "attention_run_delta": "집중지수 변화(세션)", "tbr_run_delta": "θ/β 변화(세션)",
    "elapsed_min": "경과 시간", "poor_mean": "신호 잡음", "valid_ratio": "유효 신호 비율",
}
assert set(FEATURES) | set(EXTRA_FEATURES) == set(FEATURE_LABELS)


def is_valid(s):
    return s["poor_signal"] < 50 and s["attention"] > 0


def _log(v):
    return math.log(float(v) + 1.0)


def sample_bands(s):
    """샘플 1개의 밴드 기반 지표. (tbr, engagement, alpha_theta, rel dict|None)"""
    theta, delta = float(s["theta"]), float(s["delta"])
    alpha = float(s["low_alpha"]) + float(s["high_alpha"])
    beta = float(s["low_beta"]) + float(s["high_beta"])
    gamma = float(s["low_gamma"]) + float(s["high_gamma"])
    total = delta + theta + alpha + beta + gamma
    tbr = _log(theta) - _log(beta)
    eng = _log(beta) - _log(alpha + theta)
    at = _log(alpha) - _log(theta)
    rel = None
    if total > 0:
        rel = {"alpha_rel": alpha / total, "beta_rel": beta / total, "high_beta_rel": float(s["high_beta"]) / total,
               "theta_rel": theta / total, "delta_rel": delta / total, "gamma_rel": gamma / total}
    return tbr, eng, at, rel


class WindowStream:
    """1Hz 샘플을 시간 순서로 push 하고, 원하는 시각의 10초 윈도우 피처를 features() 로 받는다.

    학습(train.py)은 세션 샘플을 처음부터 끝까지 넣으며 5초마다 features() 를 부르고,
    실시간(eeg/pipeline.py)은 매초 push → features() 를 부른다. 두 경로가 완전히 같은 코드를 탄다.
    """

    def __init__(self, start_ts):
        self.start = float(start_ts)
        self.buf = deque()                 # 최근 CONTEXT_SEC + WINDOW_SEC 초의 샘플 (유효·무효 모두, ts 오름차순)
        self.run_att = [0.0, 0]            # 세션 누적 (현재 윈도우 밖) 집중지수 합·개수
        self.run_tbr = [0.0, 0]
        self._pending = deque()            # 아직 "누적"에 들어가지 않은 유효 샘플 (현재 윈도우 안에 있을 수 있음)

    def push(self, s):
        """s: dict(ts, attention, meditation, poor_signal, 8밴드). ts 가 뒤로 가면 무시."""
        ts = float(s["ts"])
        if self.buf and ts < self.buf[-1]["ts"]:
            return
        x = {"ts": ts, "attention": float(s["attention"]), "meditation": float(s["meditation"]),
             "poor_signal": float(s["poor_signal"]), "valid": is_valid(s), "rule_label": s.get("rule_label")}
        if x["valid"]:
            tbr, eng, at, rel = sample_bands(s)
            x.update({"tbr": tbr, "eng": eng, "at": at, "rel": rel})
            self._pending.append(x)
        self.buf.append(x)
        keep_from = ts - (CONTEXT_SEC + WINDOW_SEC) - 1.0
        while self.buf and self.buf[0]["ts"] < keep_from:
            self.buf.popleft()

    def _settle_running(self, before_ts):
        """before_ts 이전(현재 윈도우 밖)에 들어온 유효 샘플을 세션 누적 통계로 옮긴다"""
        while self._pending and self._pending[0]["ts"] <= before_ts:
            x = self._pending.popleft()
            self.run_att[0] += x["attention"]
            self.run_att[1] += 1
            self.run_tbr[0] += x["tbr"]
            self.run_tbr[1] += 1

    def features(self, now_ts):
        """now_ts 에서 끝나는 10초 윈도우의 피처 dict. 유효 샘플이 부족하면 None.
        반환 dict 에는 FEATURES 외에 `_rule_major`(윈도우 안 규칙 라벨 최빈값, 학습 소프트 라벨용)가 함께 들어간다."""
        now_ts = float(now_ts)
        w_lo = now_ts - WINDOW_SEC
        self._settle_running(w_lo)
        window = [x for x in self.buf if w_lo < x["ts"] <= now_ts]
        valid = [x for x in window if x["valid"]]
        if len(valid) < MIN_VALID:
            return None
        ctx = [x for x in self.buf if w_lo - CONTEXT_SEC < x["ts"] <= w_lo and x["valid"]]

        att = np.array([x["attention"] for x in valid])
        med = np.array([x["meditation"] for x in valid])
        t = np.array([x["ts"] for x in valid]) - valid[0]["ts"]
        slope = float(np.polyfit(t, att, 1)[0]) if len(valid) >= 3 and t[-1] > t[0] else 0.0
        tbr = float(np.mean([x["tbr"] for x in valid]))
        eng = float(np.mean([x["eng"] for x in valid]))
        at = float(np.mean([x["at"] for x in valid]))
        rels = [x["rel"] for x in valid if x["rel"]]
        rel = {k: float(np.mean([r[k] for r in rels])) for k in ("alpha_rel", "beta_rel", "high_beta_rel", "theta_rel",
                                                                   "delta_rel", "gamma_rel")} if rels else \
            {k: 0.0 for k in ("alpha_rel", "beta_rel", "high_beta_rel", "theta_rel", "delta_rel", "gamma_rel")}

        att_mean = float(att.mean())
        if len(ctx) >= MIN_CONTEXT:
            ctx_att = float(np.mean([x["attention"] for x in ctx]))
            ctx_tbr = float(np.mean([x["tbr"] for x in ctx]))
            ctx_eng = float(np.mean([x["eng"] for x in ctx]))
        else:
            ctx_att, ctx_tbr, ctx_eng = att_mean, tbr, eng
        run_att = self.run_att[0] / self.run_att[1] if self.run_att[1] >= MIN_CONTEXT else att_mean
        run_tbr = self.run_tbr[0] / self.run_tbr[1] if self.run_tbr[1] >= MIN_CONTEXT else tbr

        labels = [x["rule_label"] for x in valid if x.get("rule_label") in ("focus", "relax", "drowsy")]
        # 동률이면 고정 순서(focus → relax → drowsy)로 해소: set 순회 순서(해시 시드)에 따라 학습 결과가 달라지지 않게
        major = max(("focus", "relax", "drowsy"), key=labels.count) if labels else None

        return {
            "attention_mean": att_mean, "attention_std": float(att.std()), "attention_slope": slope,
            "meditation_mean": float(med.mean()), "meditation_std": float(med.std()),
            "theta_beta_ratio": tbr, "engagement": eng, "alpha_theta_ratio": at,
            **rel,
            "attention_ctx_delta": att_mean - ctx_att, "tbr_ctx_delta": tbr - ctx_tbr, "engagement_ctx_delta": eng - ctx_eng,
            "attention_run_delta": att_mean - run_att, "tbr_run_delta": tbr - run_tbr,
            "elapsed_min": float(min(MAX_ELAPSED_MIN, max(0.0, (now_ts - self.start) / 60.0))),
            "poor_mean": float(np.mean([x["poor_signal"] for x in window])),
            "valid_ratio": len(valid) / len(window),
            "_rule_major": major,
        }


def session_windows(samples, start_ts, length_sec, step=STEP_SEC):
    """세션 전체를 10초 윈도우(step 초 간격)로 자른다. samples 는 ts 오름차순 dict 목록.
    반환: [(center_offset_sec, features)] — features 는 WindowStream.features() 결과"""
    if not samples:
        return []
    start_ts = float(start_ts)
    end = max(float(length_sec), float(samples[-1]["ts"]) - start_ts + 1.0)
    stream = WindowStream(start_ts)
    out, i, n = [], 0, len(samples)
    t = float(WINDOW_SEC)
    while t <= end + 1e-6:
        now = start_ts + t
        while i < n and float(samples[i]["ts"]) <= now:
            stream.push(samples[i])
            i += 1
        f = stream.features(now)
        if f is not None:
            out.append((t - WINDOW_SEC / 2, f))
        t += step
    return out


def vector(f):
    return [float(f[k]) for k in FEATURES]
