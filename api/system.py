"""/api/system · /api/eeg · 개발자 도구(/api/dev/*)

개발자 도구는 config.DEV_TOOLS 가 켜져 있을 때만 동작한다 (시뮬레이터 모드 기본 ON, 헤드셋 모드 기본 OFF → 404).
"""
import random
from datetime import datetime, timedelta

from flask import Blueprint, abort, jsonify, request, session

import config
import db
from core import MATERIALS, current_uid, err, forget_summary, login_required
from eeg import pipeline

bp = Blueprint("system", __name__)


@bp.get("/api/system")
def api_system():
    f = pipeline.frame_for(current_uid())
    src = pipeline.source_info()
    sim = config.EEG_SOURCE == "simulator"
    mode = None
    if sim:
        from eeg.simulator import SIM
        mode = SIM.mode
    return jsonify({"mode": "live", "version": config.VERSION,
                    "eeg": {"connected": src["connected"], "source": "simulator" if sim else "tgc",
                            "poor_signal": f["poorSignalLevel"]},
                    "simulator": {"available": sim and config.DEV_TOOLS, "mode": mode}})


@bp.get("/api/eeg")
def api_eeg():
    return jsonify(pipeline.frame_for(current_uid()))


def _dev_only():
    if not config.DEV_TOOLS:
        abort(404)


@bp.post("/api/dev/eeg")
def api_dev_eeg():
    _dev_only()
    if config.EEG_SOURCE != "simulator":
        abort(404)
    from eeg.simulator import MODES, SIM
    mode = (request.get_json(silent=True) or {}).get("mode")
    if mode not in MODES:
        return err(400, "invalid", "mode는 auto/focus/relax/drowsy/noise/off 중 하나")
    SIM.set_mode(mode)
    return jsonify({"ok": True, "mode": mode})


@bp.post("/api/dev/seed")
@login_required
def api_dev_seed():
    _dev_only()
    uid = current_uid()
    if db.scalar("SELECT 1 FROM sessions WHERE user_id = :u LIMIT 1", u=uid):
        return err(409, "not_empty", "이미 학습 기록이 있는 계정에는 넣을 수 없어요. 새 계정에서 시도하세요")
    n = seed_demo(uid)
    db.run("UPDATE users SET onboarded = 1 WHERE user_id = :u", u=uid)
    from ml import train
    res = train.train_user(uid)          # 시연 계정은 모델까지 바로 만든다 (진짜 LightGBM 학습)
    if isinstance(res, str):
        print(f"[DEV] 시연 기록 모델 학습 건너뜀: {res}")
    return jsonify({"ok": True, "sessions": n})


@bp.post("/api/dev/reset")
def api_dev_reset():
    _dev_only()
    sids = [r["session_id"] for r in db.rows("SELECT session_id FROM sessions")]
    db.run("DELETE FROM users")             # 세션·샘플·오답노트·모델 CASCADE
    forget_summary(*sids)
    for uid in list(pipeline.ACTIVE):
        pipeline.on_session_closed(uid)
    session.clear()
    return jsonify({"ok": True})


# ─── 시연 기록 (mock_server.seed_demo 와 같은 흐름, MySQL에 저장) ─────────
SAMPLE_SQL = ("INSERT INTO eeg_samples (session_id, ts, attention, meditation, poor_signal, delta, theta, low_alpha, "
              "high_alpha, low_beta, high_beta, low_gamma, high_gamma, rule_label, ml_label) VALUES (:session_id, :ts, "
              ":attention, :meditation, :poor_signal, :delta, :theta, :low_alpha, :high_alpha, :low_beta, :high_beta, "
              ":low_gamma, :high_gamma, :rule_label, NULL)")
NOTES = ["", "", "관계대명사 what 용법", "빈칸 추론 — 근거 문장 못 찾음", "어법: 수일치", "순서배열 연결어 놓침"]


def seed_demo(uid):
    from eeg.simulator import STATES, gen_session_samples
    rng = random.Random(42 + uid)
    mats = list(MATERIALS.values())
    scored_mats = [m for m in mats if m["question_count"] or m["category"] == "예상문제"] or mats
    now = datetime.now().replace(microsecond=0)
    plan_days = [20, 19, 17, 16, 15, 13, 12, 11, 10, 9, 8, 6, 5, 4, 4, 3, 2, 1, 1, 0]
    count = 0
    for i, d in enumerate(plan_days):
        hour = rng.choice([16, 19, 20, 20, 21, 21, 22, 23]) if d else max(0, min(now.hour - 1, 21))
        start = (now - timedelta(days=d)).replace(hour=hour, minute=rng.randint(0, 50), second=0)
        if d == 0 and start > now - timedelta(minutes=60):
            start = now - timedelta(minutes=rng.randint(70, 110))
        minutes = rng.randint(16, 44)
        growth, late = i / len(plan_days), 1.0 if hour >= 22 else 0.0
        f = max(0.08, 0.28 + 0.3 * growth + rng.uniform(-0.12, 0.12) - 0.15 * late)
        dr = max(0.05, 0.25 - 0.12 * growth + rng.uniform(-0.06, 0.08) + 0.18 * late)
        mix = {"focus": f, "relax": max(0.1, 1 - f - dr), "drowsy": dr}
        mat = rng.choice(scored_mats if rng.random() < 0.8 else mats)
        samples = gen_session_samples(start.timestamp(), minutes * 60, mix, 0.04, rng)
        truth = [x.pop("_true") for x in samples]
        share = {st: truth.count(st) / len(truth) for st in STATES}
        rating = "good" if share["focus"] >= 0.45 else "bad" if share["drowsy"] >= 0.28 else "soso"
        if rng.random() < 0.15:
            rating = rng.choice(["good", "soso", "bad"])
        valid = [x["attention"] for x in samples if x["poor_signal"] < 50 and x["attention"] > 0]
        att = sum(valid) / len(valid) if valid else 50
        correct = total = None
        if (mat["question_count"] or mat["category"] == "예상문제") and rng.random() < 0.88:
            total = mat["question_count"] or 20
            wr = max(0.0, min(0.85, 0.62 - 0.0075 * att + 0.06 * (mat["difficulty"] - 2) + rng.gauss(0, 0.06)))
            correct = total - int(round(total * wr))
        sid = db.run("INSERT INTO sessions (user_id, material_id, started_at, ended_at, self_rating, correct_count, total_count) "
                     "VALUES (:u, :m, :s, :e, :r, :c, :t)", u=uid, m=mat["material_id"], s=start,
                     e=start + timedelta(minutes=minutes), r=rating, c=correct, t=total)
        for x in samples:
            x["session_id"] = sid
        db.run_many(SAMPLE_SQL, samples)
        if total and total - correct and rng.random() < 0.6:
            for q in rng.sample(range(1, total + 1), k=min(total - correct, rng.randint(1, 3))):
                resolved = d > 7 and rng.random() < 0.6
                created = start + timedelta(minutes=minutes)
                db.run("INSERT INTO wrong_notes (user_id, material_id, session_id, question_num, eeg_state, attention, note, "
                       "is_resolved, created_at, resolved_at) VALUES (:u, :m, :s, :q, :st, :a, :n, :r, :c, :ra)",
                       u=uid, m=mat["material_id"], s=sid, q=q, st=rng.choices(STATES, weights=[mix[s] for s in STATES])[0],
                       a=rng.randint(22, 85), n=rng.choice(NOTES), r=resolved, c=created,
                       ra=created + timedelta(days=2) if resolved else None)
        count += 1
    return count
