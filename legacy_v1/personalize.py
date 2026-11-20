"""
BrainLearn Engine V2 (LightGBM + Soft Labeling)
- CI (Concentration Index): highBeta / (lowAlpha + theta) 공식 적용
- 세션별 self_rating(good/soso/bad) 직접 사용 → 이중 처리 버그 수정
- 소프트 라벨링: 자가평가 + 뇌파 CI 일치도로 sample_weight 계산
- 세션 진행도(session_progress): 피로도 반영
- LightGBM: class_weight='balanced'로 클래스 불균형 처리
"""

import os
import time
import pickle
import numpy as np
import lightgbm as lgb
import db

MODEL_DIR = 'models'

FEATURE_COLS = [
    'attention', 'meditation',
    'delta', 'theta',
    'low_alpha', 'high_alpha',
    'low_beta', 'high_beta',
    'low_gamma', 'high_gamma',
    'ci_index',         # highBeta / (lowAlpha + theta + 1e-6)
    'session_progress', # 세션 내 시간 진행도 (0.0~1.0)
]


# ─── 피처 엔지니어링 ───────────────────────────────────────
def engineer_features(samples):
    """
    원시 EEG 샘플 리스트 → 파생 피처 딕셔너리 리스트
    - ci_index: 집중도 지수 (highBeta / (lowAlpha + theta))
    - session_progress: 세션 내 시간 진행도 (피로도 반영)
    """
    if not samples:
        return []

    start_time = samples[0]['timestamp']
    end_time   = samples[-1]['timestamp']
    duration   = end_time - start_time if end_time > start_time else 1.0

    result = []
    for r in samples:
        ci = r['high_beta'] / (r['low_alpha'] + r['theta'] + 1e-6)
        progress = (r['timestamp'] - start_time) / duration

        result.append({
            'attention':        r['attention'],
            'meditation':       r['meditation'],
            'delta':            r['delta'],
            'theta':            r['theta'],
            'low_alpha':        r['low_alpha'],
            'high_alpha':       r['high_alpha'],
            'low_beta':         r['low_beta'],
            'high_beta':        r['high_beta'],
            'low_gamma':        r['low_gamma'],
            'high_gamma':       r['high_gamma'],
            'ci_index':         ci,
            'session_progress': progress,
        })
    return result


# ─── 소프트 라벨링 ─────────────────────────────────────────
def calculate_soft_labels(samples, rating):
    """
    자가평가(rating) + CI 지수 조합으로 라벨과 신뢰도 가중치 계산.

    핵심 아이디어:
    - 뇌파 집중도(CI)와 자가평가가 일치하면 → 높은 신뢰도(1.0)
    - 뇌파와 자가평가가 불일치하면 → 낮은 신뢰도(0.4)
      (이 경우가 바로 "뇌파 수치 ≠ 체감 집중도"인 사용자 고유 패턴)
    - ML이 이 가중치를 학습하면서 개인화됨

    rating: 'good' / 'soso' / 'bad'
    반환: (labels 리스트, weights 리스트)
    """
    if not samples:
        return [], []

    ci_values = [
        r['high_beta'] / (r['low_alpha'] + r['theta'] + 1e-6)
        for r in samples
    ]
    avg_ci = float(np.mean(ci_values))

    labels  = []
    weights = []

    for ci in ci_values:
        if rating == 'good':
            labels.append('focus')
            # 체감도 좋고 뇌파 CI도 평균 이상 → 확실한 focus
            # 체감도 좋은데 뇌파 CI 낮음 → 개인 특성일 수 있음 (낮은 가중치)
            weights.append(1.0 if ci >= avg_ci else 0.4)

        elif rating == 'bad':
            labels.append('drowsy')
            # 체감도 나쁘고 뇌파 CI도 낮음 → 확실한 drowsy
            # 체감도 나쁜데 뇌파 CI는 높음 → 개인 특성 (낮은 가중치)
            weights.append(1.0 if ci <= avg_ci else 0.4)

        else:  # soso
            labels.append('relax')
            weights.append(0.8)  # 중간 신뢰도

    return labels, weights


# ─── 모델 재학습 ───────────────────────────────────────────
def retrain_user_model(user_id, min_samples=100):
    """
    세션 종료 시 백그라운드에서 호출.
    get_training_data_with_rating()으로 self_rating을 직접 가져와
    소프트 라벨링 후 LightGBM 학습.
    """
    # self_rating이 있는 세션 데이터 가져오기
    session_data = db.get_training_data_with_rating(user_id)

    if not session_data:
        print(f"[ML] user={user_id} 세션 데이터 없음")
        return None

    # 전체 샘플 수 확인
    total_samples = sum(len(sd['samples']) for sd in session_data)
    if total_samples < min_samples:
        print(f"[ML] user={user_id} 샘플 부족 ({total_samples}/{min_samples})")
        return None

    X_data, y_data, w_data = [], [], []

    for sd in session_data:
        rating  = sd['self_rating']   # 'good' / 'soso' / 'bad' (원본 그대로)
        samples = sd['samples']

        # 피처 엔지니어링
        feats = engineer_features(samples)

        # 소프트 라벨 + 가중치 계산
        labels, weights = calculate_soft_labels(samples, rating)

        for f, l, w in zip(feats, labels, weights):
            X_data.append([f[c] for c in FEATURE_COLS])
            y_data.append(l)
            w_data.append(w)

    if not X_data:
        print(f"[ML] user={user_id} 유효 데이터 없음")
        return None

    unique_labels = set(y_data)
    if len(unique_labels) < 2:
        print(f"[ML] user={user_id} 라벨 다양성 부족: {unique_labels}")
        print(f"     → 다양한 자가평가(good/soso/bad) 필요")
        return None

    # LightGBM 학습
    clf = lgb.LGBMClassifier(
        n_estimators=100,
        max_depth=6,
        learning_rate=0.05,
        class_weight='balanced',  # 클래스 불균형 자동 처리
        random_state=42,
        n_jobs=-1,
        verbose=-1,
    )
    clf.fit(X_data, y_data, sample_weight=w_data)

    # 학습 데이터 자체 정확도 (참고용)
    acc = float(clf.score(X_data, y_data))

    # 모델 저장
    os.makedirs(MODEL_DIR, exist_ok=True)
    path = os.path.join(MODEL_DIR, f'user_{user_id}.pkl')
    with open(path, 'wb') as f:
        pickle.dump({'model': clf, 'features': FEATURE_COLS}, f)

    db.save_model_meta(user_id, path, len(X_data), acc)
    print(f"[ML] user={user_id} LightGBM 학습 완료 "
          f"(sessions={len(session_data)}, samples={len(X_data)}, acc={acc:.3f})")
    return acc


# ─── 예측 캐시 ────────────────────────────────────────────
_model_cache = {}  # user_id → (mtime, bundle)


def _load_model(user_id):
    meta = db.get_active_model(user_id)
    if not meta or not os.path.exists(meta['model_path']):
        return None
    mtime = os.path.getmtime(meta['model_path'])
    cached = _model_cache.get(user_id)
    if cached and cached[0] == mtime:
        return cached[1]
    with open(meta['model_path'], 'rb') as f:
        bundle = pickle.load(f)
    _model_cache[user_id] = (mtime, bundle)
    return bundle


# ─── 실시간 예측 ───────────────────────────────────────────
def predict_state(user_id, eeg_state, session_start_time=None):
    """
    1Hz로 호출됨. 학습된 개인화 모델로 현재 인지 상태 예측.
    모델 없으면 None 반환 → app.py에서 rule-based로 fallback.
    """
    bundle = _load_model(user_id)
    if not bundle:
        return None

    p = eeg_state.get('eegPower', {})

    # CI 인덱스 계산
    ci = p.get('highBeta', 0) / (p.get('lowAlpha', 0) + p.get('theta', 0) + 1e-6)

    # 세션 진행도 (시작 시간 있으면 경과 분으로, 없으면 0)
    if session_start_time:
        progress = (time.time() - session_start_time) / 60.0
    else:
        progress = 0.0

    feat = [
        eeg_state.get('attention',  0),
        eeg_state.get('meditation', 0),
        p.get('delta',    0),
        p.get('theta',    0),
        p.get('lowAlpha', 0),
        p.get('highAlpha',0),
        p.get('lowBeta',  0),
        p.get('highBeta', 0),
        p.get('lowGamma', 0),
        p.get('highGamma',0),
        ci,
        progress,
    ]

    try:
        return bundle['model'].predict([feat])[0]
    except Exception as e:
        print(f"[ML] 예측 실패: {e}")
        return None


# ─── Feature Importance (리포트용) ─────────────────────────
def feature_importance(user_id):
    """정규화된 feature importance 반환. 리포트 페이지에서 사용."""
    bundle = _load_model(user_id)
    if not bundle:
        return []
    imps = bundle['model'].feature_importances_
    total = sum(imps) + 1e-6
    pairs = list(zip(bundle['features'], [float(x) / total for x in imps]))
    return sorted(pairs, key=lambda x: -x[1])
