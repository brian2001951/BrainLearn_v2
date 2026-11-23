"""ml/train.py · ml/predict.py 의 DB 와 무관한 로직 (소프트 라벨, 교차검증, 게이트, 스무딩)"""
import numpy as np

import config
from ml import predict, train
from ml.features import FEATURES


def test_label_weight_policy():
    assert train.label_weight("good", 20, 20) == 1.0
    assert train.label_weight("good", 10, 20) == 0.5        # 집중됐다는데 오답률 50%
    assert train.label_weight("bad", 19, 20) == 0.6         # 집중 안 됐다는데 오답률 5%
    assert train.label_weight("bad", 10, 20) == 1.0
    assert train.label_weight("soso", None, None) == 1.0


def test_agree_weight_distance():
    assert train.agree_weight("focus", "focus") == 1.0
    assert train.agree_weight("focus", "relax") == 0.5
    assert train.agree_weight("focus", "drowsy") == 0.2
    assert train.agree_weight("drowsy", "focus") == 0.2
    assert train.agree_weight("relax", None) == 1.0
    assert train.agree_weight("relax", "unknown") == 1.0


def synthetic_dataset(n_sessions=8, windows=60, noise=0.3, seed=0):
    """세션 라벨별로 집중지수 분포가 다른 가짜 데이터 (라벨: focus/relax/drowsy 순환)"""
    rng = np.random.default_rng(seed)
    labels = ["focus", "relax", "drowsy"]
    X, y, w, g, lab = [], [], [], [], {}
    centers = {"focus": 75, "relax": 50, "drowsy": 28}
    for sid in range(1, n_sessions + 1):
        L = labels[sid % 3]
        lab[sid] = L
        for _ in range(windows):
            f = rng.normal(0, 1, len(FEATURES))
            f[FEATURES.index("attention_mean")] = centers[L] + rng.normal(0, 12) + rng.normal(0, 40) * (rng.random() < noise)
            X.append(f)
            y.append(L)
            w.append(1.0)
            g.append(sid)
    return {"X": np.array(X), "y": np.array(y), "w": np.array(w), "groups": np.array(g), "labels": lab,
            "n_sessions": n_sessions, "n_samples": n_sessions * windows}


def test_cross_validate_reports_session_level_metrics():
    ds = synthetic_dataset()
    cv = train.cross_validate(ds)
    assert cv is not None
    for k in ("session_accuracy", "window_accuracy", "baseline_accuracy", "confusion", "folds", "n_eval_sessions"):
        assert k in cv
    assert cv["n_eval_sessions"] == 8 and cv["folds"] == 8 and cv["n_skipped_sessions"] == 0   # 세션 ≤ 10 → LOSO
    assert 0 <= cv["session_accuracy"] <= 100 and 0 <= cv["window_accuracy"] <= 100
    assert sum(sum(r.values()) for r in cv["confusion"].values()) == 8
    # 분리가 쉬운 데이터이므로 기준선(3/8 = 37.5%)보다 좋아야 한다
    assert cv["baseline_accuracy"] == 37.5
    assert cv["session_accuracy"] > cv["baseline_accuracy"]


def test_cross_validate_needs_two_classes():
    ds = synthetic_dataset(n_sessions=4)
    ds["y"][:] = "focus"
    ds["labels"] = {k: "focus" for k in ds["labels"]}
    assert train.cross_validate(ds) is None


def test_gate_rules(monkeypatch):
    monkeypatch.setattr(config, "ML_MIN_ACCURACY", 50.0)
    assert predict.gate(60.0, 50.0, predict.FEATURE_VERSION)["ok"]
    assert not predict.gate(49.9, 30.0, predict.FEATURE_VERSION)["ok"]           # 기준 미달
    assert not predict.gate(55.0, 55.0, predict.FEATURE_VERSION)["ok"]           # 기준선과 같음
    assert not predict.gate(90.0, 50.0, predict.FEATURE_VERSION - 1)["ok"]       # 예전 피처
    assert predict.gate(60.0, None, None)["ok"]                                  # 메타가 없는 예전 행도 허용


def test_smoother_requires_margin_and_smooths():
    s = predict.Smoother(alpha=0.5, min_margin=0.08)
    assert s.update(None) is None
    assert s.update({"focus": 0.9, "relax": 0.05, "drowsy": 0.05}) == "focus"
    # 한 번 흔들려도 EMA 때문에 바로 뒤집히지 않는다
    assert s.update({"focus": 0.2, "relax": 0.7, "drowsy": 0.1}) == "focus"
    assert s.update({"focus": 0.2, "relax": 0.7, "drowsy": 0.1}) == "relax"
    # 1·2위가 비슷하면 보류(None)
    t = predict.Smoother(alpha=1.0, min_margin=0.08)
    assert t.update({"focus": 0.36, "relax": 0.34, "drowsy": 0.30}) is None


def test_importance_sums_to_one():
    ds = synthetic_dataset(n_sessions=6, windows=40)
    clf = train.fit_full(ds)
    imp = train.importance_of(clf)
    assert len(imp) == len(FEATURES)
    assert abs(sum(i["value"] for i in imp) - 1.0) < 0.02
    assert imp == sorted(imp, key=lambda i: -i["value"])


def test_cross_validate_loso_keeps_minority_sessions():
    """세션 6개(4 focus + 2 relax): 5폴드였다면 relax 둘이 한 폴드에 묶여 폴드가 버려질 수 있다 — LOSO 는 전부 평가한다"""
    ds = synthetic_dataset(n_sessions=6, windows=30)
    ds["y"] = np.array(["relax" if g in (1, 2) else "focus" for g in ds["groups"]])
    ds["labels"] = {sid: ("relax" if sid in (1, 2) else "focus") for sid in ds["labels"]}
    cv = train.cross_validate(ds)
    assert cv["n_eval_sessions"] == 6 and cv["n_skipped_sessions"] == 0
    assert cv["baseline_accuracy"] == round(4 / 6 * 100, 1)


def test_many_sessions_use_five_folds():
    ds = synthetic_dataset(n_sessions=12, windows=20)
    cv = train.cross_validate(ds)
    assert cv["folds"] == 5 and cv["n_eval_sessions"] == 12
