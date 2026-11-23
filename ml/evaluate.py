"""개인화 모델 오프라인 평가 — 발표·책자에 쓸 숫자를 뽑는 도구.

    python -m ml.evaluate --user demo            # 아이디로
    python -m ml.evaluate --uid 3                # user_id 로
    python -m ml.evaluate --all                  # 자가평가 세션이 6개 이상인 모든 계정
    python -m ml.evaluate --user demo --json     # JSON 으로 출력

DB 에는 아무것도 저장하지 않는다 (user_models 갱신 없음). .env 의 DB_URL 을 쓴다.
출력: 세션 수 · 윈도우 수 · 세션 단위 교차검증 정확도 · 윈도우 정확도 · 다수 클래스 기준선 · 혼동행렬 · 피처 중요도
"""
import argparse
import json
import sys

import config
import db
from ml import train
from ml.features import FEATURE_VERSION

KO = {"focus": "집중", "relax": "이완", "drowsy": "졸음"}


def _user_id(args):
    if args.uid:
        return args.uid
    r = db.row("SELECT user_id FROM users WHERE username = :n", n=args.user)
    if not r:
        sys.exit(f"계정이 없습니다: {args.user}")
    return r["user_id"]


def report(uid, as_json=False):
    u = db.row("SELECT username FROM users WHERE user_id = :uid", uid=uid)
    res = train.evaluate_user(uid)
    if as_json:
        print(json.dumps({"user_id": uid, "username": u and u["username"], **res}, ensure_ascii=False, indent=2, default=str))
        return
    labels = res["dataset"]["labels"]
    print(f"\n[{u['username'] if u else uid}] (user_id {uid}) · 피처 v{FEATURE_VERSION} · 기준 정확도 {config.ML_MIN_ACCURACY:g}%")
    print(f"  자가평가 세션 {res['dataset']['n_sessions']}개 · 유효 샘플 {res['dataset']['n_samples']:,}개 · 윈도우 {res['n_windows']:,}개")
    if labels:
        from collections import Counter
        c = Counter(labels.values())
        print("  라벨 분포: " + " · ".join(f"{KO[k]} {c.get(k, 0)}" for k in ("focus", "relax", "drowsy")))
    cv = res["cv"]
    if not cv:
        print("  → 교차검증을 할 수 없어요 (세션 2개 이상, 서로 다른 평가 2종류 이상 필요)")
        return
    print(f"  세션 단위 교차검증 정확도 : {cv['session_accuracy']}%   ← 화면의 '검증 정확도'")
    print(f"  윈도우 단위 정확도         : {cv['window_accuracy']}%")
    print(f"  다수 클래스 기준선         : {cv['baseline_accuracy']}%   ({cv['n_eval_sessions']}세션 · {cv['folds']}폴드)")
    from ml import predict
    g = predict.gate(cv["session_accuracy"], cv["baseline_accuracy"], FEATURE_VERSION)
    print(f"  실시간 적용 가능           : {'예' if g['ok'] else '아니오 — ' + g['reason']}")
    print("  혼동행렬 (행 = 자가평가, 열 = 예측):")
    print("               " + "".join(f"{KO[k]:>6}" for k in ("focus", "relax", "drowsy")))
    for a in ("focus", "relax", "drowsy"):
        row = cv["confusion"][a]
        print(f"    {KO[a]:>6}     " + "".join(f"{row[b]:>6}" for b in ("focus", "relax", "drowsy")))
    print("  피처 중요도 (gain, 합 1.0):")
    for f in res["importance"][:10]:
        bar = "█" * int(round(f["value"] * 40))
        print(f"    {f['label']:<14} {f['value']:.3f} {bar}")


def main():
    if hasattr(sys.stdout, "reconfigure"):   # Windows 콘솔(cp949)에서 █ 같은 문자가 깨지지 않게
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="BrainLearn 개인화 모델 오프라인 평가")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--user", help="아이디")
    g.add_argument("--uid", type=int, help="user_id")
    g.add_argument("--all", action="store_true", help="학습 조건을 채운 모든 계정")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    if not config.DB_URL:
        sys.exit(".env 의 DB_URL 이 필요합니다")
    db.init_engine()
    if args.all:
        rows = db.rows("SELECT user_id FROM sessions WHERE ended_at IS NOT NULL AND self_rating IS NOT NULL "
                       "GROUP BY user_id HAVING COUNT(*) >= :n ORDER BY user_id", n=train.REQUIRED_SESSIONS)
        if not rows:
            sys.exit("자가평가 세션이 6개 이상인 계정이 없습니다")
        for r in rows:
            report(r["user_id"], args.json)
    else:
        report(_user_id(args), args.json)


if __name__ == "__main__":
    main()
