"""실시간 예측. 사용자별 활성 모델을 한 번 읽어서 메모리에 둔다.

상태 결정 (학습 때 검증한 방식과 같다)
- 모델 확률 → 가장 높은 상태 (argmax). 세션 리포트의 검증도 "빠진 세션의 윈도우 확률 평균 → argmax" 로 한다.
- 실시간에서는 확률을 지수이동평균으로 다듬고, 1위와 2위 확률 차이가 작으면 판단을 보류(None → 기본 규칙 사용)한다.

모델은 아래 조건(gate)을 모두 만족할 때만 실시간 상태(mlState)에 쓴다. 아니면 기본 규칙 분류를 쓴다.
- 세션 단위 교차검증 정확도 ≥ config.ML_MIN_ACCURACY
- 다수 클래스 기준선(항상 같은 답을 하는 모델)보다 높을 것
- 피처 버전이 현재 코드와 같을 것 (예전 피처로 만든 모델은 재학습 전까지 쓰지 않음)
"""
import os
import pickle
import threading

import numpy as np

import config
import db
from ml.features import FEATURE_VERSION, FEATURES, vector

CLASSES = ["focus", "relax", "drowsy"]

_cache = {}        # uid -> entry dict
_lock = threading.Lock()


def forget(uid):
    with _lock:
        _cache.pop(uid, None)


def gate(cv_accuracy, baseline_accuracy, feature_version):
    """→ {"ok": bool, "reason": str|None}"""
    if feature_version is not None and int(feature_version) != FEATURE_VERSION:
        return {"ok": False, "reason": "예전 방식으로 만든 모델이라 다음 학습 때 새 방식으로 바뀌어요"}
    if cv_accuracy is None:
        return {"ok": False, "reason": "검증 정확도가 없어요"}
    if cv_accuracy < config.ML_MIN_ACCURACY:
        return {"ok": False, "reason": f"검증 정확도({cv_accuracy:g}%)가 기준({config.ML_MIN_ACCURACY:g}%)보다 낮아요"}
    if baseline_accuracy is not None and cv_accuracy <= baseline_accuracy:
        return {"ok": False, "reason": f"검증 정확도({cv_accuracy:g}%)가 다수 클래스 기준선({baseline_accuracy:g}%)을 넘지 못했어요"}
    return {"ok": True, "reason": None}


def _load(uid):
    cols = "model_id, model_path, cv_accuracy"
    try:
        if db.column_exists("user_models", "metrics"):
            cols += ", metrics"
    except Exception:
        pass
    m = db.row(f"SELECT {cols} FROM user_models WHERE user_id = :uid AND is_active = TRUE ORDER BY model_id DESC LIMIT 1",
               uid=uid)
    entry = {"model_id": None, "model": None, "usable": False, "reason": None, "classes": CLASSES}
    if not m or not m["model_path"]:
        return entry
    path = m["model_path"] if os.path.isabs(m["model_path"]) else os.path.join(config.BASE_DIR, m["model_path"])
    try:
        with open(path, "rb") as f:
            data = pickle.load(f)
    except Exception as e:
        print(f"[ML] 모델 파일을 읽지 못했습니다 ({path}): {e}")
        return entry
    metrics = db.jload(m.get("metrics"), {}) or data.get("metrics") or {}
    fv = data.get("feature_version", metrics.get("feature_version"))
    if data.get("features") != FEATURES:
        fv = -1   # 피처 목록이 다르면 쓸 수 없다
    g = gate(float(m["cv_accuracy"]), metrics.get("baseline_accuracy"), fv)
    model = data["model"]
    return {"model_id": m["model_id"], "model": model, "usable": g["ok"], "reason": g["reason"],
            "classes": [str(c) for c in model.classes_]}


def get_entry(uid):
    with _lock:
        if uid in _cache:
            return _cache[uid]
    entry = _load(uid)
    with _lock:
        _cache[uid] = entry
    return entry


def has_model(uid):
    return get_entry(uid)["model"] is not None


def usable(uid):
    """실시간에 쓸 만한 모델인지"""
    return bool(get_entry(uid)["usable"])


def predict_proba(uid, features):
    """피처 dict → {"focus": p, "relax": p, "drowsy": p} (모델이 없으면 None)"""
    e = get_entry(uid)
    if e["model"] is None or features is None:
        return None
    try:
        p = e["model"].predict_proba(np.array([vector(features)], dtype=float))[0]
    except Exception as ex:  # pragma: no cover
        print(f"[ML] 예측 실패: {ex}")
        return None
    out = {c: 0.0 for c in CLASSES}
    for c, v in zip(e["classes"], p):
        out[c] = float(v)
    return out


def predict(uid, features):
    """피처 dict → 'focus' | 'relax' | 'drowsy' | None (스무딩 없이 한 번 예측)"""
    p = predict_proba(uid, features)
    return max(p, key=p.get) if p else None


class Smoother:
    """윈도우별 확률을 지수이동평균으로 다듬고, 확신이 있을 때만 상태를 낸다 (깜빡임 방지)"""

    def __init__(self, alpha=0.35, min_margin=0.08):
        self.alpha, self.min_margin = alpha, min_margin
        self.ema = None

    def update(self, proba):
        if proba is None:
            return None
        if self.ema is None:
            self.ema = dict(proba)
        else:
            self.ema = {k: self.alpha * proba[k] + (1 - self.alpha) * self.ema[k] for k in CLASSES}
        ranked = sorted(self.ema.items(), key=lambda kv: -kv[1])
        if ranked[0][1] - ranked[1][1] >= self.min_margin:
            return ranked[0][0]
        return None
