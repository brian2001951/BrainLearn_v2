"""ml/features.py — 학습·실시간 공용 윈도우 피처 (DB 없이 실행)"""
import math
import random

import numpy as np
import pytest

from ml.features import (EXTRA_FEATURES, FEATURE_LABELS, FEATURES, STEP_SEC, WINDOW_SEC,
                         WindowStream, is_valid, session_windows, vector)

BANDS = ("delta", "theta", "low_alpha", "high_alpha", "low_beta", "high_beta", "low_gamma", "high_gamma")


def make_samples(start, seconds, attention=70, poor=0, rule="focus", seed=0, theta=50000, beta=20000):
    rng = random.Random(seed)
    out = []
    for t in range(seconds):
        p = {b: 10000 for b in BANDS}
        p["theta"], p["low_beta"], p["high_beta"] = theta, beta // 2, beta // 2
        a = attention(t) if callable(attention) else attention
        out.append({"ts": start + t, "attention": max(0, min(100, int(a + rng.gauss(0, 2)))), "meditation": 50,
                    "poor_signal": poor(t) if callable(poor) else poor, "rule_label": rule, **p})
    return out


def test_feature_lists_are_consistent():
    assert len(FEATURES) == len(set(FEATURES))
    assert set(FEATURES) | set(EXTRA_FEATURES) == set(FEATURE_LABELS)
    # 세션 지문이 될 수 있는 값은 모델 입력이 아니어야 한다
    for k in ("elapsed_min", "poor_mean", "valid_ratio"):
        assert k not in FEATURES


def test_window_needs_enough_valid_samples():
    s = WindowStream(1000)
    for x in make_samples(1000, 5):
        s.push(x)
    assert s.features(1004) is None            # 5개 < MIN_VALID
    for x in make_samples(1005, 5):
        s.push(x)
    f = s.features(1009)
    assert f is not None and len(vector(f)) == len(FEATURES)
    assert all(math.isfinite(v) for v in vector(f))


def test_invalid_samples_are_ignored():
    s = WindowStream(0)
    for x in make_samples(0, 10, poor=lambda t: 200 if t < 5 else 0):
        s.push(x)
    assert s.features(9) is None               # 유효 샘플 5개뿐
    s2 = WindowStream(0)
    for x in make_samples(0, 10, poor=lambda t: 80 if t == 0 else 0, attention=70):
        s2.push(x)
    f = s2.features(9)
    assert f is not None and f["valid_ratio"] == pytest.approx(0.9) and f["poor_mean"] == pytest.approx(8.0)


def test_rule_major_and_band_ratios():
    s = WindowStream(0)
    for x in make_samples(0, 10, rule="drowsy", theta=80000, beta=10000):
        s.push(x)
    f = s.features(9)
    assert f["_rule_major"] == "drowsy"
    assert f["theta_beta_ratio"] > 0           # log(θ) − log(β) > 0 when θ > β
    assert 0 < f["theta_rel"] < 1 and abs(sum(f[k] for k in ("alpha_rel", "beta_rel", "theta_rel", "delta_rel", "gamma_rel")) - 1) < 1e-6


def test_context_deltas_are_causal_and_zero_without_history():
    # 처음 100초는 낮은 집중, 이후 높은 집중 → 1분 맥락·세션 누적 대비 변화량이 크게 양수
    start = 0
    s = WindowStream(start)
    samples = make_samples(start, 120, attention=lambda t: 30 if t < 100 else 90)
    for x in samples[:10]:
        s.push(x)
    f0 = s.features(9)
    assert f0["attention_ctx_delta"] == 0.0 and f0["attention_run_delta"] == 0.0   # 맥락이 없으면 0
    for x in samples[10:]:
        s.push(x)
    f = s.features(119)
    assert f["attention_ctx_delta"] > 40 and f["attention_run_delta"] > 40
    assert f["elapsed_min"] == pytest.approx(119 / 60)


def test_session_windows_match_streaming_computation():
    """학습(session_windows)과 실시간(push/features)이 같은 피처를 내야 한다"""
    start = 5000
    samples = make_samples(start, 95, attention=lambda t: 40 + t / 2, seed=3)
    wins = session_windows(samples, start, 95)
    assert wins, "윈도우가 하나는 있어야"
    assert all(w[0] - WINDOW_SEC / 2 >= 0 for w in wins)
    # 실시간처럼 1초마다 push 하고, 학습 윈도우 시각(start + center + 5)에서 features() 를 부른다
    stream = WindowStream(start)
    i = 0
    for center, f_train in wins:
        now = start + center + WINDOW_SEC / 2
        while i < len(samples) and samples[i]["ts"] <= now:
            stream.push(samples[i])
            i += 1
        f_live = stream.features(now)
        assert f_live is not None
        np.testing.assert_allclose(vector(f_live), vector(f_train), rtol=1e-9, atol=1e-9)


def test_session_windows_step_and_coverage():
    start = 0
    samples = make_samples(start, 60)
    wins = session_windows(samples, start, 60)
    centers = [c for c, _ in wins]
    assert centers[0] == pytest.approx(WINDOW_SEC / 2)
    assert all(abs((b - a) - STEP_SEC) < 1e-6 for a, b in zip(centers, centers[1:]))
    assert centers[-1] <= 60 - WINDOW_SEC / 2 + 1e-6


def test_out_of_order_sample_is_ignored():
    s = WindowStream(0)
    for x in make_samples(0, 10):
        s.push(x)
    late = make_samples(0, 1, attention=5)[0]
    s.push(late)                                # ts 0 < 마지막 ts 9 → 무시
    f = s.features(9)
    assert f["attention_mean"] > 60


def test_is_valid():
    assert is_valid({"poor_signal": 0, "attention": 50})
    assert not is_valid({"poor_signal": 50, "attention": 50})
    assert not is_valid({"poor_signal": 0, "attention": 0})
