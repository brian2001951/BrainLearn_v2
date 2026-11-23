"""블록 측정(calibrate.py) 데이터로 뇌파 분류 성능을 검증한다 — 발표에 쓸 숫자와 그림을 만드는 도구.

    python -m ml.block_eval calibration_data/min_20261124_1530.csv
    python -m ml.block_eval calibration_data/*.csv                     # 여러 명 → 사람별 + 사람 간(교차 피험자) 평가
    python -m ml.block_eval calibration_data/min_*.csv --save-thresholds   # 개인 규칙 임계값 저장 (실시간 판정에 반영)
    python -m ml.block_eval ... --perm 200 --out results/               # 순열검정 횟수 · 결과 폴더

평가 방법
- 피처: 앱 실시간 판정과 **같은 코드**(ml.features.WindowStream, 10초 윈도우)를 2초 간격으로 계산.
- 라벨: 윈도우 10초가 통째로 한 블록의 과제 구간 안(블록 시작 후 5초 이후)에 있을 때만 그 블록 조건을 붙인다.
- 교차검증: **라운드 단위 Leave-One-Round-Out** — 한 라운드(조건별 블록 1개씩)를 통째로 빼고 학습, 빠진 라운드로 시험.
  같은 블록의 겹치는 윈도우가 학습/시험에 갈라져 들어가 정확도가 부풀려지는 것과,
  시간상 가까운 블록끼리 비슷한 것(드리프트)으로 맞히는 것을 함께 막는다.
- 지표: 균형 정확도(balanced accuracy, 우연 수준 = 1/클래스 수), 블록 단위 정확도, 혼동행렬.
- 유의성: 라운드 안에서 블록 조건을 섞어(제한 순열) 같은 평가를 반복 → p값 = 우연히 이 정도 정확도가 나올 확률.
- 비교군: (a) 현재 기본 규칙(집중지수 고정 임계값) (b) 집중지수만 쓴 모델 (c) 전체 피처 LightGBM.
- 신호 점검(Berger 효과): 눈 감은 블록의 알파 상대파워 > 눈 뜬 휴식 블록인지 — 장비가 실제 뇌파를 잡는다는 근거.

과제
  T1 3조건      : 눈 감고 휴식 / 암산 / 눈 뜨고 휴식
  T2 집중 vs 휴식: 암산 vs 눈 뜨고 휴식    ← 눈 개폐 차이 없이 '인지 부하'만 다른 핵심 비교
  T3 집중 vs 이완: 암산 vs 휴식 2종         ← 앱의 집중/이완 판단과 같은 구도
"""
import argparse
import csv
import glob
import json
import os
import sys
from collections import Counter, defaultdict

import numpy as np

from ml.features import FEATURE_LABELS, FEATURES, WINDOW_SEC, WindowStream, vector

STEP = 2.0
SETTLE = 5.0      # 블록 시작 후 이 시간은 전환 구간으로 보고 뺀다
COND_KO = {"eyes_closed": "눈 감고 휴식", "arithmetic": "암산(집중)", "eyes_open": "눈 뜨고 휴식"}
COND_ORDER = ["arithmetic", "eyes_open", "eyes_closed"]
COLORS = {"arithmetic": "#2a78d6", "eyes_open": "#eb6834", "eyes_closed": "#1baf7a"}
TASKS = {
    "T1": {"name": "3조건 (눈감음/암산/눈뜸)", "map": {"eyes_closed": "eyes_closed", "arithmetic": "arithmetic",
                                                    "eyes_open": "eyes_open"}},
    "T2": {"name": "집중 vs 휴식(눈 뜸)", "map": {"arithmetic": "focus", "eyes_open": "relax"}},
    "T3": {"name": "집중 vs 이완(휴식 2종)", "map": {"arithmetic": "focus", "eyes_open": "relax", "eyes_closed": "relax"}},
}
ATT_IDX = FEATURES.index("attention_mean")
FAST_LGBM = dict(n_estimators=120, learning_rate=0.05, num_leaves=7, min_child_samples=10, subsample=0.8,
                 subsample_freq=1, colsample_bytree=0.8, reg_lambda=1.0, class_weight="balanced", verbose=-1,
                 random_state=42, n_jobs=1)
NUM = ("ts", "attention", "meditation", "poor_signal", "delta", "theta", "low_alpha", "high_alpha", "low_beta",
       "high_beta", "low_gamma", "high_gamma")


# ─── 데이터 ──────────────────────────────────────────────────────────
def load(paths):
    """→ {person: [sample dict, ...]} (ts 오름차순). 같은 사람의 여러 파일은 블록 번호를 이어 붙인다."""
    people = defaultdict(list)
    for p in paths:
        with open(p, encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        if not rows:
            continue
        person = rows[0]["person"]
        offset = (max(x["block_uid"] for x in people[person]) + 1) if people[person] else 0
        for r in rows:
            s = {k: float(r[k]) for k in NUM}
            s.update(person=person, round=int(r["round"]), block=int(r["block"]), condition=r["condition"],
                     phase=r["phase"], block_uid=offset + int(r["block"]), file=os.path.basename(p))
            s["round_uid"] = f'{os.path.basename(p)}#{s["round"]}'

            people[person].append(s)
    for k in people:
        people[k].sort(key=lambda s: s["ts"])
    return dict(people)


def windows(samples):
    """한 사람의 샘플 → 라벨 붙은 윈도우 목록 [{x, condition, block, ts, att, alpha_rel, ...}]"""
    # 블록별 과제 구간 [시작, 끝]
    span = {}
    for s in samples:
        if s["phase"] == "task":
            lo, hi = span.get(s["block_uid"], (s["ts"], s["ts"]))
            span[s["block_uid"]] = (min(lo, s["ts"]), max(hi, s["ts"]))
    cond_of = {s["block_uid"]: s["condition"] for s in samples}
    round_of = {s["block_uid"]: s["round_uid"] for s in samples}
    stream = WindowStream(samples[0]["ts"])
    out, i, n = [], 0, len(samples)
    t = samples[0]["ts"] + WINDOW_SEC
    end = samples[-1]["ts"]
    while t <= end + 1e-6:
        while i < n and samples[i]["ts"] <= t:
            stream.push(samples[i])
            i += 1
        f = stream.features(t)
        if f is not None:
            blk = next((b for b, (lo, hi) in span.items() if lo + SETTLE <= t - WINDOW_SEC and t <= hi + 0.5), None)
            if blk is not None:
                out.append({"x": vector(f), "f": f, "condition": cond_of[blk], "block": blk, "round": round_of[blk],
                            "ts": t})
        t += STEP
    return out


# ─── 분류·평가 ───────────────────────────────────────────────────────
def _balanced_acc(y, pred, classes):
    rec = [np.mean(pred[y == c] == c) for c in classes if np.any(y == c)]
    return float(np.mean(rec))


def logo_eval(X, y, groups, classes, model="lgbm", folds=None):
    """Leave-One-Round-Out (라운드 = 조건별 블록 1개씩) → dict(balanced, window_acc, block_acc, confusion)
    folds: 윈도우별 폴드 id (라운드). 라운드를 통째로 빼면 학습 데이터의 클래스 균형이 유지되고,
    시간상 가까운 블록끼리의 유사성(뇌파 드리프트)으로 맞히는 것도 막는다."""
    folds = groups if folds is None else folds
    from lightgbm import LGBMClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    pred = np.empty(len(y), dtype=object)
    proba = np.zeros((len(y), len(classes)))
    for g in np.unique(folds):
        te = folds == g
        tr = ~te
        if len(set(y[tr])) < len(classes):
            pred[te] = Counter(y[tr]).most_common(1)[0][0]
            continue
        if model == "lgbm":
            clf = LGBMClassifier(**FAST_LGBM)
            Xtr, Xte = X[tr], X[te]
        else:   # 집중지수 하나만 쓴 로지스틱 회귀
            clf = make_pipeline(StandardScaler(), LogisticRegression(class_weight="balanced", max_iter=500))
            Xtr, Xte = X[tr][:, [ATT_IDX]], X[te][:, [ATT_IDX]]
        clf.fit(Xtr, y[tr])
        p = clf.predict_proba(Xte)
        cls = list(clf.classes_)
        for j, c in enumerate(classes):
            if c in cls:
                proba[te, j] = p[:, cls.index(c)]
        pred[te] = [classes[k] for k in proba[te].argmax(axis=1)]
    return summarize(y, pred.astype(str), groups, classes, proba)


def summarize(y, pred, groups, classes, proba=None):
    conf = {a: {b: int(np.sum((y == a) & (pred == b))) for b in classes} for a in classes}
    blk_ok = []
    for g in np.unique(groups):
        m = groups == g
        truth = y[m][0]
        if proba is not None:
            bp = classes[int(proba[m].mean(axis=0).argmax())]
        else:
            bp = Counter(pred[m]).most_common(1)[0][0]
        blk_ok.append(bp == truth)
    return {"balanced": _balanced_acc(y, pred, classes), "window_acc": float(np.mean(pred == y)),
            "block_acc": float(np.mean(blk_ok)), "n_blocks": int(len(blk_ok)), "confusion": conf}


def rule_baseline(F, y, classes):
    """현재 앱 기본 규칙(eeg.pipeline.rule_state: 집중지수 ≥65 집중 / ≥40 이완 / 그 외 졸음)을 과제 라벨에 대응"""
    from eeg.pipeline import rule_state
    out = []
    for f in F:
        st = rule_state(int(round(f["attention_mean"])), 0)
        if "focus" in classes:
            out.append("focus" if st == "focus" else "relax")
        else:   # 3조건: 규칙은 집중/비집중만 구분 가능 → 집중이면 암산, 아니면 눈 뜨고 휴식으로 본다
            out.append("arithmetic" if st == "focus" else "eyes_open")
    return np.array(out)


def permutation_p(X, y, groups, classes, observed, n_perm, folds, seed=0):
    """라운드 안에서 블록 조건을 섞어(실험 설계를 유지한 제한 순열) 같은 평가를 반복 → (p값, 순열 평균)"""
    if n_perm <= 0:
        return None, None
    rng = np.random.default_rng(seed)
    blocks = np.unique(groups)
    blk_label = {g: y[groups == g][0] for g in blocks}
    blk_fold = {g: folds[groups == g][0] for g in blocks}
    import itertools
    per_fold = []
    for fd in sorted(set(blk_fold.values())):
        bs = [g for g in blocks if blk_fold[g] == fd]
        per_fold.append((bs, sorted(set(itertools.permutations([blk_label[g] for g in bs])))))
    total = int(np.prod([len(opts) for _, opts in per_fold]))
    if total <= n_perm:   # 가능한 배치가 적으면 전부 계산 (정확 순열검정)
        relabels = itertools.product(*[opts for _, opts in per_fold])
    else:
        relabels = ([opts[rng.integers(len(opts))] for _, opts in per_fold] for _ in range(n_perm))
    scores = []
    for combo in relabels:
        perm = {}
        for (bs, _), labs in zip(per_fold, combo):
            perm.update(zip(bs, labs))
        yp = np.array([perm[g] for g in groups])
        scores.append(logo_eval(X, yp, groups, classes, folds=folds)["balanced"])
    scores = np.array(scores)
    if total <= n_perm:   # 정확 검정: 실제 배치도 목록 안에 들어 있다
        return float(np.mean(scores >= observed - 1e-12)), float(scores.mean())
    return float((1 + np.sum(scores >= observed - 1e-12)) / (1 + len(scores))), float(scores.mean())


def run_task(W, task, n_perm):
    mp = TASKS[task]["map"]
    W = [w for w in W if w["condition"] in mp]
    if not W:
        return None
    y = np.array([mp[w["condition"]] for w in W])
    classes = [c for c in dict.fromkeys(mp[k] for k in COND_ORDER if k in mp)]
    groups = np.array([f'{w.get("person", "")}#{w["block"]}' for w in W])
    folds = np.array([w["round"] for w in W])
    if len(set(y)) < 2 or len(set(folds)) < 2:
        return {"name": TASKS[task]["name"], "error": "라운드가 2회 이상 필요합니다"}
    X = np.array([w["x"] for w in W])
    full = logo_eval(X, y, groups, classes, "lgbm", folds)
    att = logo_eval(X, y, groups, classes, "att", folds)
    rule = summarize(y, rule_baseline([w["f"] for w in W], y, classes), groups, classes)
    p, perm_mean = permutation_p(X, y, groups, classes, full["balanced"], n_perm, folds)
    return {"name": TASKS[task]["name"], "classes": classes, "n_windows": int(len(y)), "chance": 1 / len(classes),
            "lgbm": full, "attention_only": att, "rule": rule, "p_value": p, "perm_mean": perm_mean}


def importance(W):
    from lightgbm import LGBMClassifier
    mp = TASKS["T2"]["map"]
    W = [w for w in W if w["condition"] in mp]
    if len({w["condition"] for w in W}) < 2:
        return []
    clf = LGBMClassifier(**{**FAST_LGBM, "importance_type": "gain"})
    clf.fit(np.array([w["x"] for w in W]), np.array([mp[w["condition"]] for w in W]))
    imp = clf.feature_importances_ / (clf.feature_importances_.sum() or 1)
    return sorted(((FEATURE_LABELS[k], float(v)) for k, v in zip(FEATURES, imp)), key=lambda kv: -kv[1])


# ─── 신호 점검 · 기술 통계 ───────────────────────────────────────────
def describe(W):
    by = defaultdict(list)
    for w in W:
        by[w["condition"]].append(w["f"])
    keys = ("attention_mean", "meditation_mean", "alpha_rel", "beta_rel", "theta_rel", "theta_beta_ratio")
    return {c: {k: float(np.mean([f[k] for f in by[c]])) for k in keys} | {"n": len(by[c])}
            for c in COND_ORDER if by[c]}


def berger_check(W):
    """라운드별로 눈 감은 블록 α 상대파워 > 눈 뜬 휴식 블록 인지"""
    blk = defaultdict(list)
    cond = {}
    for w in W:
        blk[w["block"]].append(w["f"]["alpha_rel"])
        cond[w["block"]] = w["condition"]
    closed = [np.mean(v) for b, v in blk.items() if cond[b] == "eyes_closed"]
    opened = [np.mean(v) for b, v in blk.items() if cond[b] == "eyes_open"]
    if not closed or not opened:
        return None
    pairs = list(zip(sorted(closed), sorted(opened)))
    return {"closed_mean": float(np.mean(closed)), "open_mean": float(np.mean(opened)),
            "ratio": float(np.mean(closed) / max(1e-9, np.mean(opened))),
            "closed_gt_open_all": bool(min(closed) > max(opened)), "n_pairs": len(pairs)}


def thresholds(samples, W):
    """개인 규칙 임계값. 집중 = 휴식(눈 뜸)과 암산 평균의 중간, 졸음 = 눈 뜬 휴식 때 집중지수 하위 10%"""
    att_open = [s["attention"] for s in samples if s["condition"] == "eyes_open" and s["phase"] == "task"
                and s["poor_signal"] < 50 and s["attention"] > 0]
    att_task = [s["attention"] for s in samples if s["condition"] == "arithmetic" and s["phase"] == "task"
                and s["poor_signal"] < 50 and s["attention"] > 0]
    if len(att_open) < 30 or len(att_task) < 30:
        return None
    m_open, m_task = float(np.mean(att_open)), float(np.mean(att_task))
    gap = m_task - m_open
    focus = int(round(min(80, max(35, (m_open + m_task) / 2)))) if gap >= 5 else 65
    drowsy = int(round(min(focus - 10, max(10, np.percentile(att_open, 10)))))
    return {"focus": focus, "drowsy": drowsy, "rest_mean": round(m_open, 1), "task_mean": round(m_task, 1),
            "gap": round(gap, 1), "used_default_focus": gap < 5}


# ─── 출력 ────────────────────────────────────────────────────────────
def pct(v):
    return "-" if v is None else f"{v * 100:.1f}%"


def print_task(r):
    if r is None:
        return
    print(f"\n  ▶ {r['name']}")
    if "error" in r:
        print(f"    {r['error']}")
        return
    print(f"    윈도우 {r['n_windows']}개 · 블록 {r['lgbm']['n_blocks']}개 · 우연 수준 {pct(r['chance'])}")
    print(f"    {'방법':<22}{'균형정확도':>10}{'블록정확도':>10}")
    for key, label in (("rule", "현재 규칙(고정 임계값)"), ("attention_only", "집중지수만 (로지스틱)"),
                       ("lgbm", "전체 피처 LightGBM")):
        m = r[key]
        print(f"    {label:<22}{pct(m['balanced']):>10}{pct(m['block_acc']):>10}")
    if r["p_value"] is not None:
        print(f"    순열검정: p = {r['p_value']:.3f} (라벨 섞었을 때 평균 {pct(r['perm_mean'])})"
              + ("  → 우연 아님 (p<0.05)" if r["p_value"] < 0.05 else "  → 우연과 구분 안 됨"))
    cls = r["classes"]
    print("    혼동행렬 (행=정답, 열=예측, LightGBM 윈도우 기준)")
    print("      " + "".join(f"{c[:10]:>12}" for c in cls))
    for a in cls:
        print(f"      {a[:10]:<10}" + "".join(f"{r['lgbm']['confusion'][a][b]:>12}" for b in cls))


def figure(person, samples, W, res, path):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib import font_manager
    except ImportError:
        print("  (matplotlib 이 없어 그림은 건너뜀: pip install matplotlib)")
        return
    have = {f.name for f in font_manager.fontManager.ttflist}
    for name in ("Malgun Gothic", "AppleGothic", "NanumGothic", "Noto Sans CJK KR"):
        if name in have:
            plt.rcParams["font.family"] = name
            break
    plt.rcParams["axes.unicode_minus"] = False
    fig = plt.figure(figsize=(13, 7.5))
    gs = fig.add_gridspec(2, 3, height_ratios=[1, 1.05], hspace=0.45, wspace=0.32)

    # (a) 타임라인
    ax = fig.add_subplot(gs[0, :])
    t0 = samples[0]["ts"]
    spans = defaultdict(lambda: [1e18, -1e18])
    cond = {}
    for s in samples:
        if s["phase"] == "task":
            sp = spans[s["block_uid"]]
            sp[0], sp[1] = min(sp[0], s["ts"]), max(sp[1], s["ts"])
            cond[s["block_uid"]] = s["condition"]
    for b, (lo, hi) in spans.items():
        ax.axvspan((lo - t0) / 60, (hi - t0) / 60, color=COLORS[cond[b]], alpha=0.14, lw=0)
    ok = [s for s in samples if s["poor_signal"] < 50 and s["attention"] > 0]
    tt = np.array([(s["ts"] - t0) / 60 for s in ok])
    att = np.array([s["attention"] for s in ok])
    k = 10
    sm = np.convolve(att, np.ones(k) / k, mode="same") if len(att) > k else att
    ax.plot(tt, sm, color="#333333", lw=1.6, label="집중지수 (10초 평균)")
    ax.set_ylabel("집중지수")
    ax.set_xlabel("시간 (분)")
    ax.set_ylim(0, 100)
    ax.set_title(f"{person} — 블록별 집중지수 (배경색 = 과제 조건)", loc="left", fontsize=11, pad=22)
    handles = [plt.Rectangle((0, 0), 1, 1, color=COLORS[c], alpha=0.35) for c in COND_ORDER]
    ax.legend(handles + [ax.lines[0]], [COND_KO[c] for c in COND_ORDER] + ["집중지수 (10초 평균)"],
              loc="lower right", bbox_to_anchor=(1, 1.0), fontsize=8, ncol=4, frameon=False)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.grid(axis="y", color="#e6e6e6", lw=0.8)

    # (b)(c) 조건별 분포
    for col, (key, label) in enumerate((("attention_mean", "집중지수 (윈도우 평균)"), ("alpha_rel", "α 상대파워"))):
        ax = fig.add_subplot(gs[1, col])
        data = [[w["f"][key] for w in W if w["condition"] == c] for c in COND_ORDER]
        bp = ax.boxplot(data, widths=0.5, patch_artist=True, showfliers=False)
        for patch, c in zip(bp["boxes"], COND_ORDER):
            patch.set_facecolor(COLORS[c])
            patch.set_alpha(0.55)
            patch.set_edgecolor(COLORS[c])
        for med in bp["medians"]:
            med.set_color("#222222")
        ax.set_xticks(range(1, 4), [COND_KO[c] for c in COND_ORDER], fontsize=8)
        ax.set_title(label, loc="left", fontsize=10)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.grid(axis="y", color="#e6e6e6", lw=0.8)

    # (d) 방법별 균형 정확도 (T2)
    ax = fig.add_subplot(gs[1, 2])
    r = res.get("T2")
    if r and "error" not in r:
        names = ["현재 규칙", "집중지수만", "LightGBM"]
        vals = [r["rule"]["balanced"] * 100, r["attention_only"]["balanced"] * 100, r["lgbm"]["balanced"] * 100]
        bars = ax.bar(names, vals, color=["#b9b9b4", "#86b6ef", "#2a78d6"], width=0.55)
        ax.axhline(r["chance"] * 100, color="#888888", ls="--", lw=1)
        ax.text(-0.42, r["chance"] * 100 + 1.5, "우연 수준", fontsize=8, color="#666666", ha="left")
        for b, v in zip(bars, vals):
            ax.text(b.get_x() + b.get_width() / 2, v + 1.5, f"{v:.0f}%", ha="center", fontsize=9)
        ax.set_ylim(0, 105)
        sub = f" (p={r['p_value']:.3f})" if r["p_value"] is not None else ""
        ax.set_title(f"집중 vs 휴식 균형정확도{sub}", loc="left", fontsize=10)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.grid(axis="y", color="#e6e6e6", lw=0.8)
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"  그림 저장: {path}")


def evaluate_person(person, samples, args):
    W = windows(samples)
    for w in W:
        w["person"] = person
    print("\n" + "=" * 72)
    print(f" [{person}] 샘플 {len(samples)}개 · 라벨 윈도우 {len(W)}개 (10초 창, {STEP:g}초 간격)")
    print("=" * 72)
    if not W:
        print("  라벨 윈도우가 없습니다 — 신호가 나빴거나 측정이 너무 짧습니다.")
        return None
    valid = sum(1 for s in samples if s["phase"] == "task" and s["poor_signal"] < 50 and s["attention"] > 0)
    task = sum(1 for s in samples if s["phase"] == "task")
    print(f"  과제 구간 유효 신호 비율: {valid / max(1, task) * 100:.1f}%")

    desc = describe(W)
    print("\n  조건별 평균         집중지수  안정지수   α상대   β상대   θ상대   θ/β(log)")
    for c, d in desc.items():
        print(f"    {COND_KO[c]:<14}{d['attention_mean']:8.1f}{d['meditation_mean']:9.1f}{d['alpha_rel']:8.3f}"
              f"{d['beta_rel']:8.3f}{d['theta_rel']:8.3f}{d['theta_beta_ratio']:9.2f}")
    bc = berger_check(W)
    if bc:
        verdict = "확인됨 ✔" if bc["closed_gt_open_all"] else ("평균적으로 확인" if bc["ratio"] > 1 else "확인 안 됨 ✘ (착용 상태 점검)")
        print(f"\n  신호 점검(Berger 효과: 눈 감으면 α↑): 눈감음 {bc['closed_mean']:.3f} vs 눈뜸 {bc['open_mean']:.3f} "
              f"(×{bc['ratio']:.2f}) → {verdict}")

    res = {t: run_task(W, t, args.perm) for t in TASKS}
    for t in TASKS:
        print_task(res[t])
    imp = importance(W)
    if imp:
        print("\n  집중 vs 휴식 구분에 중요한 피처 (상위 6)")
        for name, v in imp[:6]:
            print(f"    {name:<18}{v * 100:5.1f}%")

    th = thresholds(samples, W)
    if th:
        print(f"\n  개인 규칙 임계값 제안: 집중 ≥ {th['focus']} / 졸음 < {th['drowsy']} "
              f"(휴식 평균 {th['rest_mean']}, 암산 평균 {th['task_mean']}, 차이 {th['gap']})"
              + ("  ※ 차이가 작아 집중 기준은 기본값 유지" if th["used_default_focus"] else ""))
        if args.save_thresholds:
            os.makedirs(os.path.join("models", "rule_thresholds"), exist_ok=True)
            p = os.path.join("models", "rule_thresholds", f"{person}.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump(th, f, ensure_ascii=False, indent=2)
            print(f"  → 저장: {p}  (로그인 아이디가 '{person}' 인 계정의 실시간 판정에 서버 재시작 없이 반영)")

    os.makedirs(args.out, exist_ok=True)
    figure(person, samples, W, res, os.path.join(args.out, f"block_eval_{person}.png"))
    out = {"person": person, "n_samples": len(samples), "n_windows": len(W), "describe": desc, "berger": bc,
           "tasks": res, "importance": imp[:10], "thresholds": th}
    with open(os.path.join(args.out, f"block_eval_{person}.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2, default=str)
    return W


def cross_subject(all_W, args):
    """사람 하나를 통째로 빼고 나머지로 학습 (Leave-One-Person-Out). 피처는 사람별로 표준화."""
    from lightgbm import LGBMClassifier
    people = sorted(all_W)
    if len(people) < 2:
        return
    print("\n" + "=" * 72)
    print(f" [교차 피험자] {len(people)}명 — 처음 보는 사람에게도 통하는가 (사람별 표준화 후 Leave-One-Person-Out)")
    print("=" * 72)
    for t in ("T2", "T3"):
        mp = TASKS[t]["map"]
        X, y, who = [], [], []
        for p in people:
            W = [w for w in all_W[p] if w["condition"] in mp]
            if not W:
                continue
            Xp = np.array([w["x"] for w in W])
            Xp = (Xp - Xp.mean(axis=0)) / (Xp.std(axis=0) + 1e-9)
            X.append(Xp)
            y += [mp[w["condition"]] for w in W]
            who += [p] * len(W)
        X, y, who = np.vstack(X), np.array(y), np.array(who)
        classes = ["focus", "relax"]
        accs = []
        for p in people:
            te = who == p
            if not te.any() or len(set(y[~te])) < 2:
                continue
            clf = LGBMClassifier(**FAST_LGBM).fit(X[~te], y[~te])
            accs.append((p, _balanced_acc(y[te], clf.predict(X[te]), classes)))
        print(f"\n  ▶ {TASKS[t]['name']}: 평균 균형정확도 {pct(np.mean([a for _, a in accs]))} (우연 50%)")
        for p, a in accs:
            print(f"    {p:<14}{pct(a)}")


def main():
    ap = argparse.ArgumentParser(description="블록 측정 데이터로 뇌파 분류 검증")
    ap.add_argument("files", nargs="+", help="calibrate.py 가 만든 CSV (와일드카드 가능)")
    ap.add_argument("--perm", type=int, default=100, help="순열검정 반복 횟수 (0이면 생략, 기본 100)")
    ap.add_argument("--out", default="calibration_results")
    ap.add_argument("--save-thresholds", action="store_true", help="개인 규칙 임계값을 models/rule_thresholds/ 에 저장")
    args = ap.parse_args()
    paths = sorted({p for f in args.files for p in (glob.glob(f) or [f])})
    missing = [p for p in paths if not os.path.exists(p)]
    if missing:
        sys.exit(f"파일이 없습니다: {missing}")
    people = load(paths)
    all_W = {}
    for person, samples in people.items():
        W = evaluate_person(person, samples, args)
        if W:
            all_W[person] = W
    cross_subject(all_W, args)
    print(f"\n결과 JSON·그림: {args.out}/")


if __name__ == "__main__":
    main()
