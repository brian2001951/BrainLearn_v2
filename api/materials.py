"""학습 자료: /api/materials*, /materials/file/<id>  (계약서 §4)"""
import os
import random
from collections import Counter
from datetime import date

from flask import Blueprint, Response, abort, jsonify, request, send_file

import config
import db
from auth import current_uid, login_required
from eeg import pipeline as eeg_pipeline
from services import (CATEGORY_DIFFICULTY, CATEGORY_ORDER, active_session, cat_key, duration_seconds, eeg_summaries,
                      eeg_summary, iso, make_score, material_public, materials_map, r1, user_sessions)

bp = Blueprint("materials", __name__)

EMPTY_MSTAT = {"sessions": 0, "minutes": 0.0, "last_studied_at": None, "avg_attention": None,
               "last_score": None, "best_wrong_rate": None, "wrong_open": 0}


def material_stats(uid):
    """자료별 내 학습 통계"""
    sessions = list(reversed(user_sessions(uid, extra_where=" AND material_id IS NOT NULL")))  # 오래된 순
    sums = eeg_summaries(sessions)
    out = {}
    for s in sessions:
        st = out.setdefault(s["material_id"], {**EMPTY_MSTAT, "_att": [], "_sec": 0})
        st["sessions"] += 1
        st["_sec"] += duration_seconds(s)
        st["last_studied_at"] = iso(s["started_at"])
        a = sums[s["session_id"]]["avg_attention"]
        if a is not None:
            st["_att"].append(a)
        sc = make_score(s["correct_count"], s["total_count"])
        if sc:
            st["last_score"] = sc
            if st["best_wrong_rate"] is None or sc["wrong_rate"] < st["best_wrong_rate"]:
                st["best_wrong_rate"] = sc["wrong_rate"]
    for r in db.rows("SELECT material_id, COUNT(*) AS n FROM wrong_notes WHERE user_id = :uid AND is_resolved = FALSE "
                     "AND material_id IS NOT NULL GROUP BY material_id", uid=uid):
        out.setdefault(r["material_id"], {**EMPTY_MSTAT, "_att": [], "_sec": 0})["wrong_open"] = int(r["n"])
    for st in out.values():
        att = st.pop("_att")
        st["minutes"] = r1(st.pop("_sec") / 60)
        st["avg_attention"] = r1(sum(att) / len(att)) if att else None
    return out


@bp.get("/api/materials")
@login_required
def api_materials():
    cat, q = request.args.get("category"), (request.args.get("q") or "").strip().lower()
    mats = materials_map()
    items = [m for m in mats.values() if (not cat or m["category"] == cat) and (not q or q in m["title"].lower())]
    items.sort(key=lambda m: (cat_key(m["category"]), m["title"]))
    cats = Counter(m["category"] for m in mats.values())
    stats = material_stats(current_uid())
    order = CATEGORY_ORDER + sorted(c for c in cats if c not in CATEGORY_ORDER)
    return jsonify({
        "items": [{**material_public(m), "stats": stats.get(m["material_id"], dict(EMPTY_MSTAT))} for m in items],
        "categories": [{"name": c, "count": cats[c], "difficulty": CATEGORY_DIFFICULTY.get(c, 1)}
                       for c in order if cats.get(c)],
    })


@bp.get("/api/materials/<int:mid>")
@login_required
def api_material(mid):
    m = materials_map().get(mid) or materials_map(force=True).get(mid)
    if not m:
        abort(404)
    return jsonify(material_public(m))


def placeholder_pdf(mid):
    """PDF 파일이 PC에 없을 때 보여줄 1페이지 안내 PDF (외부 라이브러리 없이)"""
    text = "BrainLearn - material file not found under static/materials/"
    stream = f"BT /F1 16 Tf 60 760 Td ({text}) Tj ET\nBT /F1 12 Tf 60 730 Td (material id: {mid}) Tj ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = "%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offs)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF"
    return out.encode("latin-1")


_missing_logged = set()


@bp.get("/materials/file/<int:mid>")
@login_required
def material_file(mid):
    m = materials_map().get(mid)
    if not m:
        abort(404)
    rel = (m["file_path"] or "").replace("\\", "/")
    full = os.path.realpath(os.path.join(config.BASE_DIR, rel))
    root = os.path.realpath(config.MATERIAL_ROOT)
    if os.path.commonpath([full, root]) == root and os.path.isfile(full):
        mime = {"pdf": "application/pdf"}.get(m["file_type"])
        return send_file(full, mimetype=mime, conditional=True)
    if mid not in _missing_logged:
        _missing_logged.add(mid)
        print(f"[자료] 파일이 없어 안내 PDF를 보냅니다: {rel}")
    return Response(placeholder_pdf(mid), mimetype="application/pdf")


@bp.get("/api/materials/recommend")
@login_required
def api_recommend():
    uid = current_uid()
    limit = max(1, min(20, request.args.get("limit", 5, type=int)))
    sessions = user_sessions(uid)
    act = active_session(uid)
    pipe = eeg_pipeline.get()
    frame = pipe.frame_for(uid) if pipe else None
    if act and frame and frame["connected"] and frame["stableState"] != "unknown":
        basis, state = "live", frame["stableState"]
        level = {"focus": "hard", "relax": "mid"}.get(state, "easy")
        reason = {"focus": "집중 상태 최고조 — 고난도 도전 타이밍", "relax": "이완 상태 — 중급으로 리듬 유지",
                  "drowsy": "졸음 감지 — 기초부터 가볍게"}[state]
    elif sessions:
        last = sessions[0]
        basis, state = "history", eeg_summary(last)["dominant_state"]
        sc = make_score(last["correct_count"], last["total_count"])
        if last["self_rating"] == "good" and (sc is None or sc["wrong_rate"] <= 20):
            level, reason = "hard", "직전 세션 집중도 우수 — 한 단계 위로 도전"
        elif last["self_rating"] == "bad" or (sc and sc["wrong_rate"] >= 40):
            level, reason = "easy", "직전 세션이 어려웠어요 — 기초부터 다시"
        else:
            level, reason = "mid", "직전 세션 보통 — 중급으로 꾸준히"
    else:
        basis, state, level, reason = "first", "unknown", "easy", "첫 학습 — 기초 자료부터 시작해요"

    mats = materials_map()
    diffs = {"easy": [1], "mid": [2, 3], "hard": [3, 4]}[level]
    recent = {s["material_id"] for s in sessions[:5]}
    items, used = [], set()
    for r in db.rows("SELECT material_id, COUNT(*) AS n FROM wrong_notes WHERE user_id = :uid AND is_resolved = FALSE "
                     "AND material_id IS NOT NULL GROUP BY material_id ORDER BY n DESC, material_id LIMIT 2", uid=uid):
        m = mats.get(r["material_id"])
        if m and len(items) < limit:
            items.append({**material_public(m), "reason": f"오답노트 {int(r['n'])}문항 복습 필요", "tag": "wrong"})
            used.add(m["material_id"])
    pool = [m for m in mats.values() if int(m["difficulty"]) in diffs and m["material_id"] not in used]
    rng = random.Random(f"{uid}-{level}-{date.today()}")
    pool.sort(key=lambda m: m["material_id"])
    rng.shuffle(pool)
    pool.sort(key=lambda m: m["material_id"] in recent)
    for m in pool:
        if len(items) >= limit:
            break
        tag = "review" if m["material_id"] in recent else "state"
        items.append({**material_public(m), "reason": "최근 학습한 자료 — 복습" if tag == "review" else reason, "tag": tag})
    return jsonify({"basis": basis, "state": state, "level": level, "reason": reason, "items": items[:limit]})
