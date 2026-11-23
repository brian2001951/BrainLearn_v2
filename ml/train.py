"""개인화 모델 학습 (BACKEND_GUIDE.md §5).

라벨
- 세션 자가평가 good→focus, soso→relax, bad→drowsy 를 그 세션의 모든 윈도우에 붙인다 (약한 라벨).
- 소프트 라벨 가중치 = 성적 일치 가중치 × 규칙 일치 가중치
  · 성적: good인데 오답률 ≥40% → 0.5, bad인데 ≤15% → 0.6, 그 외 1.0  (도움말에 안내된 정책)
  · 규칙: 윈도우의 기본 규칙 분류(attention 기준)가 세션 라벨과 같으면 1.0, 이웃 상태(집중↔이완, 이완↔졸음)면 0.5,
          정반대(집중↔졸음)면 0.2 — 한 세션 안에서 상태가 바뀐 구간의 라벨 잡음을 줄인다.
- 클래스 불균형: class_weight="balanced"

평가 (화면의 cv_accuracy)
- 세션 단위 GroupKFold (group = session_id) 로 **세션을 통째로 빼고** 검증한다.
- 빠진 세션의 모든 윈도우 예측 확률을 평균 → 가장 높은 상태 = 그 세션의 예측. 자가평가와 맞으면 정답.
  = "이 모델이 처음 보는 세션의 자가평가를 뇌파만 보고 맞히는 비율" (session_accuracy = cv_accuracy)
- 참고용으로 윈도우 단위 정확도(window_accuracy)와 다수 클래스 기준선(baseline_accuracy)도 함께 저장한다.
  모델은 cv_accuracy ≥ ML_MIN_ACCURACY 이고 기준선보다 높을 때만 실시간 상태에 쓴다 (ml/predict.py usable).

마지막에 전체 데이터로 다시 학습해서 models/user_{uid}_{model_id}.pkl 로 저장한다.
"""
import json
import os
import pickle
import threading
import traceback
from collections import Counter

import numpy as np

import config
import db
from ml.features import FEATURE_LABELS, FEATURE_VERSION, FEATURES, session_windows, vector
from services import iso, now

REQUIRED_SESSIONS = 6
LABEL = {"good": "focus", "soso": "relax", "bad": "drowsy"}
CLASSES = ["focus", "relax", "drowsy"]
LGBM_PARAMS = dict(n_estimators=200, learning_rate=0.05, num_leaves=15, min_child_samples=20,
                   subsample=0.8, subsample_freq=1, colsample_bytree=0.8, reg_lambda=1.0,
                   class_weight="balanced", verbose=-1, random_state=42, n_jobs=1)
SAMPLE_COLS = ("ts, attention, meditation, poor_signal, delta, theta, low_alpha, high_alpha, low_beta, high_beta, "
               "low_gamma, high_gamma, rule_label")

_training = set()
_last_error = {}
_lock = threading.Lock()


def is_training(uid):
    with _lock:
        return uid in _training


def last_error(uid):
    return _last_error.get(uid)


# ─── 소프트 라벨 ─────────────────────────────────────────────────────
def label_weight(rating, correct, total):
    """자가평가와 성적이 어긋나면 라벨 신뢰도를 낮춘다"""
    if total:
        wr = (total - correct) / total * 100
        if rating == "good" and wr >= 40:
            return 0.5
        if rating == "bad" and wr <= 15:
            return 0.6
    return 1.0


_ORDER = {"focus": 0, "relax": 1, "drowsy": 2}


def agree_weight(label, rule_major):
    """윈도우의 규칙 분류 최빈값과 세션 라벨의 거리에 따른 가중치"""
    if rule_major not in _ORDER:
        return 1.0
    d = abs(_ORDER[label] - _ORDER[rule_major])
    return (1.0, 0.5, 0.2)[d]


# ─── 데이터 ──────────────────────────────────────────────────────────
def progress(uid):
    rated = db.rows("SELECT self_rating, COUNT(*) AS n FROM sessions WHERE user_id = :uid AND ended_at IS NOT NULL "
                    "AND self_rating IS NOT NULL GROUP BY self_rating", uid=uid)
    ratings = {k: 0 for k in ("good", "soso", "bad")}
    for r in rated:
        ratings[r["self_rating"]] = int(r["n"])
    n = sum(ratings.values())
    kinds = sum(1 for v in ratings.values() if v)
    ready = n >= REQUIRED_SESSIONS and kinds >= 2
    return {"labeled_sessions": n, "required_sessions": REQUIRED_SESSIONS, "ratings": ratings, "ready": ready}


def rated_sessions(uid):
    return db.rows("SELECT session_id, started_at, ended_at, self_rating, correct_count, total_count FROM sessions "
                   "WHERE user_id = :uid AND ended_at IS NOT NULL AND self_rating IS NOT NULL ORDER BY started_at",
                   uid=uid)


def session_samples(sid):
    return db.rows(f"SELECT {SAMPLE_COLS} FROM eeg_samples WHERE session_id = :sid ORDER BY ts", sid=sid)


def build_dataset(uid, sessions=None):
    """→ dict(X, y, w, groups, labels{sid: label}, n_sessions, n_samples)"""
    sessions = sessions if sessions is not None else rated_sessions(uid)
    X, y, w, groups, labels = [], [], [], [], {}
    n_samples = 0
    for s in sessions:
        smp = session_samples(s["session_id"])
        if not smp:
            continue
        start = s["started_at"].timestamp()
        length = (s["ended_at"] - s["started_at"]).total_seconds()
        wins = session_windows(smp, start, length)
        if not wins:
            continue
        lab = LABEL[s["self_rating"]]
        base_w = label_weight(s["self_rating"], s["correct_count"], s["total_count"])
        for _, f in wins:
            X.append(vector(f))
            y.append(lab)
            w.append(base_w * agree_weight(lab, f.get("_rule_major")))
            groups.append(s["session_id"])
        labels[s["session_id"]] = lab
        n_samples += sum(1 for x in smp if x["poor_signal"] < 50 and x["attention"] > 0)
    return {"X": np.array(X, dtype=float), "y": np.array(y), "w": np.array(w, dtype=float),
            "groups": np.array(groups), "labels": labels, "n_sessions": len(labels), "n_samples": n_samples}


# ─── 평가 ────────────────────────────────────────────────────────────
def _proba_matrix(clf, X):
    """clf.predict_proba 를 CLASSES 순서의 (n, 3) 행렬로 (학습 폴드에 없던 클래스는 0)"""
    p = clf.predict_proba(X)
    out = np.zeros((len(X), len(CLASSES)))
    for j, c in enumerate(clf.classes_):
        out[:, CLASSES.index(str(c))] = p[:, j]
    return out


def cross_validate(ds):
    """세션 단위 GroupKFold 교차검증.
    바깥에서 세션을 통째로 빼고 학습한 뒤, 빠진 세션의 윈도우 예측 확률을 평균해 그 세션의 상태를 정한다 (argmax).
    → dict(session_accuracy, window_accuracy, baseline_accuracy, confusion, oof_scores, folds, n_eval_sessions)"""
    from lightgbm import LGBMClassifier
    from sklearn.model_selection import GroupKFold

    X, y, w, groups, labels = ds["X"], ds["y"], ds["w"], ds["groups"], ds["labels"]
    n_groups = len(labels)
    if n_groups < 2 or len(set(y.tolist())) < 2:
        return None
    # 세션이 10개 이하면 세션 하나씩 빼는 LOSO — 세션 6개를 5폴드로 나누면 소수 클래스 세션 둘이 한 폴드에 묶여
    # 학습 폴드에 그 클래스가 없어지고(폴드 버림) 지표가 100%/100% 로 퇴화할 수 있다
    k = n_groups if n_groups <= 10 else 5
    sess_pred, sess_score, win_ok, win_n, folds, skipped = {}, {}, 0, 0, 0, 0
    for tr, te in GroupKFold(n_splits=k).split(X, y, groups):
        if len(set(y[tr].tolist())) < 2:
            skipped += len(set(groups[te].tolist()))
            continue
        clf = LGBMClassifier(**LGBM_PARAMS)
        clf.fit(X[tr], y[tr], sample_weight=w[tr])
        p_te = _proba_matrix(clf, X[te])
        pred = np.array([CLASSES[i] for i in p_te.argmax(axis=1)])
        win_ok += int((pred == y[te]).sum())
        win_n += len(te)
        for sid in set(groups[te].tolist()):
            m = groups[te] == sid
            mean_p = p_te[m].mean(axis=0)
            sess_pred[int(sid)] = CLASSES[int(mean_p.argmax())]
            # 집중 점수 = P(focus) − P(drowsy): 리포트에서 세션 간 비교용
            sess_score[int(sid)] = round(float(mean_p[0] - mean_p[2]), 4)
        folds += 1
    if not sess_pred:
        return None
    confusion = {a: {b: 0 for b in CLASSES} for a in CLASSES}
    correct = 0
    for sid, pred in sess_pred.items():
        truth = labels[sid]
        confusion[truth][pred] += 1
        correct += int(pred == truth)
    n_eval = len(sess_pred)
    majority = Counter(labels[sid] for sid in sess_pred).most_common(1)[0][1]
    return {"session_accuracy": round(correct / n_eval * 100, 1),
            "window_accuracy": round(win_ok / win_n * 100, 1) if win_n else None,
            "baseline_accuracy": round(majority / n_eval * 100, 1),
            "confusion": confusion, "oof_scores": {str(s): v for s, v in sess_score.items()},
            "folds": folds, "n_eval_sessions": n_eval, "n_skipped_sessions": skipped}


def importance_of(clf):
    raw = dict(zip(FEATURES, (float(v) for v in clf.feature_importances_)))
    tot = sum(raw.values()) or 1.0
    return [{"feature": k, "label": FEATURE_LABELS[k], "value": round(v / tot, 3)}
            for k, v in sorted(raw.items(), key=lambda kv: -kv[1])]


def fit_full(ds):
    """전체 데이터로 최종 모델 학습"""
    from lightgbm import LGBMClassifier
    clf = LGBMClassifier(**{**LGBM_PARAMS, "importance_type": "gain"})
    clf.fit(ds["X"], ds["y"], sample_weight=ds["w"])
    return clf


def evaluate_user(uid):
    """DB 에 저장하지 않고 학습·검증만 해서 결과를 돌려준다 (ml/evaluate.py, 테스트용)"""
    ds = build_dataset(uid)
    cv = cross_validate(ds) if ds["n_sessions"] else None
    imp = importance_of(fit_full(ds)) if cv else []
    return {"dataset": {k: ds[k] for k in ("n_sessions", "n_samples", "labels")}, "n_windows": int(len(ds["y"])),
            "cv": cv, "importance": imp}


# ─── 학습 ────────────────────────────────────────────────────────────
def _has_metrics_column():
    try:
        return bool(db.scalar("SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = DATABASE() "
                              "AND table_name = 'user_models' AND column_name = 'metrics'"))
    except Exception:
        return False


def train_user(uid):
    """동기 학습. 성공하면 model 메타 dict, 실패하면 None (이유는 last_error)"""
    p = progress(uid)
    if not p["ready"]:
        _last_error[uid] = None
        return None
    ds = build_dataset(uid)
    if ds["n_sessions"] < 2 or len(set(ds["y"].tolist())) < 2:
        _last_error[uid] = ("뇌파가 기록된 자가평가 세션이 부족해요 — 헤드셋을 쓰고 서로 다른 평가의 세션을 "
                            "더 진행하면 모델이 만들어집니다")
        return None
    cv = cross_validate(ds)
    if cv is None:
        _last_error[uid] = "교차검증을 할 수 있을 만큼 평가가 다양하지 않아요 — 다른 자가평가 세션이 더 필요합니다"
        return None
    clf = fit_full(ds)
    importance = importance_of(clf)
    classes = [c for c in CLASSES if c in set(clf.classes_.tolist())]
    trained_at = now()
    acc = cv["session_accuracy"]
    metrics = {"feature_version": FEATURE_VERSION, "n_windows": int(len(ds["y"])), **cv}
    os.makedirs(config.MODEL_DIR, exist_ok=True)
    has_metrics = _has_metrics_column()
    with db.tx() as c:
        db.execute("UPDATE user_models SET is_active = FALSE WHERE user_id = :uid", conn=c, uid=uid)
        cols = "user_id, model_path, sessions, samples, cv_accuracy, classes, importance, trained_at, is_active"
        vals = ":uid, '', :s, :n, :cv, :cl, :imp, :t, TRUE"
        params = dict(uid=uid, s=ds["n_sessions"], n=ds["n_samples"], cv=acc, cl=json.dumps(classes),
                      imp=json.dumps(importance, ensure_ascii=False), t=trained_at)
        if has_metrics:
            cols += ", metrics"
            vals += ", :met"
            params["met"] = json.dumps(metrics, ensure_ascii=False)
        _, mid = db.execute(f"INSERT INTO user_models ({cols}) VALUES ({vals})", conn=c, **params)
        rel = f"models/user_{uid}_{mid}.pkl"
        with open(os.path.join(config.BASE_DIR, rel), "wb") as f:
            pickle.dump({"model": clf, "features": FEATURES, "feature_version": FEATURE_VERSION, "classes": classes,
                         "model_id": mid, "metrics": metrics}, f)
        db.execute("UPDATE user_models SET model_path = :p WHERE model_id = :mid", conn=c, p=rel, mid=mid)
    _last_error[uid] = None
    from ml import predict
    predict.forget(uid)
    return {"model_id": mid, "cv_accuracy": acc, "trained_at": iso(trained_at), "sessions": ds["n_sessions"],
            "samples": ds["n_samples"], "metrics": metrics}


def train_async(uid, on_done=None):
    """세션 종료 응답을 먼저 보내고 백그라운드에서 학습 (응답 지연 금지)"""
    with _lock:
        if uid in _training:
            return False
        _training.add(uid)

    def work():
        res = None
        try:
            res = train_user(uid)
        except Exception as e:  # pragma: no cover
            _last_error[uid] = "모델 학습 중 오류가 났어요. 서버 창의 로그를 확인하세요"
            print(f"[ML] user {uid} 학습 실패: {e}")
            traceback.print_exc()
        finally:
            with _lock:
                _training.discard(uid)
        if res:
            m = res["metrics"]
            print(f"[ML] user {uid} 모델 갱신 — 세션 정확도 {res['cv_accuracy']}% (기준선 {m['baseline_accuracy']}%, "
                  f"윈도우 {m['window_accuracy']}%) · 세션 {res['sessions']}개 · 유효 샘플 {res['samples']}개")
            if on_done:
                on_done(uid, res)

    threading.Thread(target=work, daemon=True).start()
    return True


# ─── 상태 ────────────────────────────────────────────────────────────
def active_model_row(uid):
    cols = "model_id, model_path, trained_at, sessions, samples, cv_accuracy, classes, importance"
    if _has_metrics_column():
        cols += ", metrics"
    return db.row(f"SELECT {cols} FROM user_models WHERE user_id = :uid AND is_active = TRUE "
                  "ORDER BY model_id DESC LIMIT 1", uid=uid)


def model_status(uid):
    from ml import predict
    p = progress(uid)
    m = active_model_row(uid)
    active, importance = None, []
    if m:
        metrics = db.jload(m.get("metrics"), {}) or {}
        acc = round(float(m["cv_accuracy"]), 1)
        # 실시간 파이프라인이 실제로 쓰는 판단(피클의 피처 목록 검사 포함)을 그대로 보여준다
        entry = predict.get_entry(uid)
        if entry.get("model_id") == m["model_id"]:
            gate = {"ok": bool(entry["usable"]), "reason": entry.get("reason")}
        else:
            gate = predict.gate(acc, metrics.get("baseline_accuracy"), metrics.get("feature_version"))
        active = {"trained_at": iso(m["trained_at"]), "sessions": int(m["sessions"]), "samples": int(m["samples"]),
                  "cv_accuracy": acc, "classes": db.jload(m["classes"], CLASSES),
                  "window_accuracy": metrics.get("window_accuracy"),
                  "baseline_accuracy": metrics.get("baseline_accuracy"),
                  "min_accuracy": config.ML_MIN_ACCURACY,
                  "in_use": gate["ok"], "reason": gate["reason"]}
        importance = db.jload(m["importance"], [])
    n = p["labeled_sessions"]
    if p["ready"]:
        if active and not active["in_use"]:
            msg = active["reason"] + " — 실시간 상태는 기본 분류를 써요. 세션이 쌓이면 자동으로 다시 학습해요"
        elif active:
            msg = "모델이 활성화되어 실시간 상태 판단에 쓰이고 있어요"
        elif last_error(uid):
            msg = last_error(uid)
        else:
            msg = "학습 조건 충족 — 다음 세션 종료 시 모델이 생성됩니다"
    elif n < REQUIRED_SESSIONS:
        msg = f"자가평가 세션 {REQUIRED_SESSIONS - n}개를 더 완료하면 개인화 모델이 생성됩니다"
    else:
        msg = "서로 다른 자가평가(집중됨/보통/집중 안 됨)가 2가지 이상 필요합니다"
    p["message"] = msg
    return {"active": active, "importance": importance, "progress": p, "training": is_training(uid)}
