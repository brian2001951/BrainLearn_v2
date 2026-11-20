"""개인화 모델 · 시스템 상태 · EEG · 개발자 도구  (계약서 §3, §10)"""
import random
from datetime import datetime, timedelta

from flask import Blueprint, jsonify, request

import config
import db
from api.sessions import emit_model_updated
from auth import current_uid, login_required
from eeg import pipeline as eeg_pipeline
from ml import train as ml_train
from services import err, eeg_summaries, forget_summary, materials_map

bp = Blueprint("model", __name__)
SIMULATOR = None   # app.py 가 시뮬레이터 모드일 때 채운다


@bp.get("/api/model")
@login_required
def api_model():
    return jsonify(ml_train.model_status(current_uid()))


@bp.post("/api/model/retrain")
@login_required
def api_model_retrain():
    uid = current_uid()
    st = ml_train.model_status(uid)
    if not st["progress"]["ready"]:
        return err(400, "not_ready", st["progress"]["message"])
    if st["training"]:
        return err(409, "busy", "이미 학습 중입니다")
    ml_train.train_async(uid, on_done=emit_model_updated)
    return jsonify({"ok": True}), 202


@bp.get("/api/system")
def api_system():
    p = eeg_pipeline.get()
    f = p.frame_for(current_uid()) if p else eeg_pipeline.Pipeline._blank("")
    return jsonify({"mode": "live", "version": config.VERSION,
                    "eeg": {"connected": bool(f["connected"]), "source": config.EEG_SOURCE,
                            "poor_signal": int(f["poorSignalLevel"])},
                    "simulator": {"available": SIMULATOR is not None,
                                  "mode": SIMULATOR.mode if SIMULATOR else None}})


@bp.get("/api/eeg")
def api_eeg():
    p = eeg_pipeline.get()
    return jsonify(p.frame_for(current_uid()) if p else eeg_pipeline.Pipeline._blank("EEG 처리기가 꺼져 있습니다"))


# ─── 개발자 도구 (EEG_SOURCE=simulator 일 때만) ──────────────────────
@bp.post("/api/dev/eeg")
@login_required
def api_dev_eeg():
    if SIMULATOR is None:
        return err(404, "not_found", "시뮬레이터 모드에서만 쓸 수 있습니다")
    mode = (request.get_json(silent=True) or {}).get("mode")
    if mode not in ("auto", "focus", "relax", "drowsy", "noise", "off"):
        return err(400, "invalid", "mode는 auto/focus/relax/drowsy/noise/off 중 하나")
    SIMULATOR.set_mode(mode)
    return jsonify({"ok": True, "mode": mode})


@bp.post("/api/dev/reset")
def api_dev_reset():
    # 실제 DB에는 다른 사람 계정·기록도 있으므로 전체 삭제를 막는다 (DB를 비우려면 DB_SETUP.md 참고)
    return err(403, "forbidden", "실제 백엔드에서는 전체 초기화를 할 수 없어요. 내 기록만 지우려면 회원 탈퇴를 이용하세요")


@bp.post("/api/dev/seed")
@login_required
def api_dev_seed():
    """시연용 3주치 기록 (시뮬레이터 모드 + 기록이 없는 계정만). 개인화 모델도 실제로 학습한다"""
    if SIMULATOR is None:
        return err(404, "not_found", "시뮬레이터 모드에서만 쓸 수 있습니다")
    uid = current_uid()
    if db.scalar("SELECT COUNT(*) FROM sessions WHERE user_id = :uid", uid=uid):
        return err(409, "not_empty", "이미 학습 기록이 있는 계정에는 넣을 수 없어요. 새 계정에서 시도하세요")
    n = seed_demo(uid)
    db.execute("UPDATE users SET onboarded = TRUE WHERE user_id = :uid", uid=uid)
    ml_train.train_async(uid, on_done=emit_model_updated)
    return jsonify({"ok": True, "sessions": n})


def seed_demo(uid):
    from eeg.simulator import gen_session_samples
    from eeg.pipeline import BAND_COLS
    rng = random.Random(42 + uid)
    mats = list(materials_map(force=True).values())
    if not mats:
        return 0
    scored_mats = [m for m in mats if m["question_count"] or m["category"] == "예상문제"] or mats
    now = datetime.now()
    plan_days = [20, 19, 17, 16, 15, 13, 12, 11, 10, 9, 8, 6, 5, 4, 4, 3, 2, 1, 1, 0]
    cols = "session_id, ts, attention, meditation, poor_signal, " + ", ".join(BAND_COLS) + ", rule_label, ml_label"
    vals = ":session_id, :ts, :attention, :meditation, :poor_signal, " + ", ".join(f":{c}" for c in BAND_COLS) + \
           ", :rule_label, :ml_label"
    count = 0
    for i, d in enumerate(plan_days):
        hour = rng.choice([16, 19, 20, 20, 21, 21, 22, 23]) if d else max(0, min(now.hour - 1, 21))
        start = (now - timedelta(days=d)).replace(hour=hour, minute=rng.randint(0, 50), second=0, microsecond=0)
        if d == 0 and start > now - timedelta(minutes=60):
            start = now - timedelta(minutes=rng.randint(70, 110))
        minutes = rng.randint(16, 44)
        growth = i / len(plan_days)
        late = 1.0 if hour >= 22 else 0.0
        f = max(0.08, 0.28 + 0.3 * growth + rng.uniform(-0.12, 0.12) - 0.15 * late)
        dr = max(0.05, 0.25 - 0.12 * growth + rng.uniform(-0.06, 0.08) + 0.18 * late)
        mix = {"focus": f, "relax": max(0.1, 1 - f - dr), "drowsy": dr}
        mat = rng.choice(scored_mats if rng.random() < 0.8 else mats)
        samples = gen_session_samples(start.timestamp(), minutes * 60, mix, 0.04, rng)
        end = start + timedelta(minutes=minutes)
        with db.tx() as c:
            _, sid = db.execute("INSERT INTO sessions (user_id, material_id, started_at, ended_at, notes) "
                                "VALUES (:uid, :mid, :s, :e, '')", conn=c, uid=uid, mid=mat["material_id"], s=start, e=end)
            for x in samples:
                x["session_id"] = sid
            for k in range(0, len(samples), 1000):
                db.executemany(f"INSERT INTO eeg_samples ({cols}) VALUES ({vals})", samples[k:k + 1000], conn=c)
        summ = eeg_summaries([{"session_id": sid, "ended_at": end}])[sid]
        att = summ["avg_attention"] or 50
        rating = "good" if summ["focus_ratio"] >= 45 else "bad" if summ["drowsy_ratio"] >= 28 else "soso"
        if rng.random() < 0.15:
            rating = rng.choice(["good", "soso", "bad"])
        correct = total = None
        if (mat["question_count"] or mat["category"] == "예상문제") and rng.random() < 0.88:
            total = mat["question_count"] or 20
            wr = max(0.0, min(0.85, 0.62 - 0.0075 * att + 0.06 * (int(mat["difficulty"]) - 2) + rng.gauss(0, 0.06)))
            correct = total - int(round(total * wr))
        db.execute("UPDATE sessions SET self_rating = :r, correct_count = :c, total_count = :t WHERE session_id = :sid",
                   r=rating, c=correct, t=total, sid=sid)
        if total and total - correct and rng.random() < 0.6:
            for q in rng.sample(range(1, total + 1), k=min(total - correct, rng.randint(1, 3))):
                resolved = d > 7 and rng.random() < 0.6
                db.execute("INSERT INTO wrong_notes (user_id, material_id, session_id, question_num, eeg_state, attention, "
                           "note, is_resolved, created_at, resolved_at) VALUES (:uid, :mid, :sid, :q, :st, :att, :note, "
                           ":res, :ca, :ra)", uid=uid, mid=mat["material_id"], sid=sid, q=q,
                           st=rng.choices(["focus", "relax", "drowsy"], weights=[mix[s] for s in ("focus", "relax", "drowsy")])[0],
                           att=rng.randint(22, 85), res=resolved,
                           note=rng.choice(["", "", "관계대명사 what 용법", "빈칸 추론 — 근거 문장 못 찾음", "어법: 수일치",
                                            "순서배열 연결어 놓침"]),
                           ca=end, ra=end + timedelta(days=2) if resolved else None)
        forget_summary(sid)
        count += 1
    return count
