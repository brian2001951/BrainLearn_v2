"""오답노트: /api/wrongnote*  (계약서 §7)"""
from flask import Blueprint, abort, jsonify, request

import db
from auth import current_uid, login_required
from services import STATES, err, get_session, iso, materials_map, now

bp = Blueprint("wrongnote", __name__)

WN_COLS = ("wrongnote_id, user_id, material_id, session_id, question_num, eeg_state, attention, note, is_resolved, "
           "created_at, resolved_at")


def wrong_public(w, mats=None):
    mats = mats if mats is not None else materials_map()
    m = mats.get(w["material_id"])
    return {"wrongnote_id": w["wrongnote_id"],
            "material": {"material_id": m["material_id"], "title": m["title"], "category": m["category"],
                         "unit": m["unit"]} if m else None,
            "session_id": w["session_id"], "question_num": w["question_num"], "eeg_state": w["eeg_state"],
            "attention": int(w["attention"]), "note": w["note"] or "", "is_resolved": bool(w["is_resolved"]),
            "created_at": iso(w["created_at"]), "resolved_at": iso(w["resolved_at"])}


def own_wrong_or_404(wid):
    w = db.row(f"SELECT {WN_COLS} FROM wrong_notes WHERE wrongnote_id = :wid", wid=wid)
    if not w or w["user_id"] != current_uid():
        abort(404)
    return w


@bp.get("/api/wrongnote")
@login_required
def api_wrongnote():
    uid = current_uid()
    status = request.args.get("status", "open")
    cond = {"open": " AND is_resolved = FALSE", "resolved": " AND is_resolved = TRUE"}.get(status, "")
    items = db.rows(f"SELECT {WN_COLS} FROM wrong_notes WHERE user_id = :uid{cond} "
                    "ORDER BY created_at DESC, wrongnote_id DESC", uid=uid)
    counts = db.row("SELECT SUM(is_resolved = FALSE) AS o, SUM(is_resolved = TRUE) AS r FROM wrong_notes "
                    "WHERE user_id = :uid", uid=uid) or {}
    by = {k: 0 for k in (*STATES, "unknown")}
    for r in db.rows("SELECT eeg_state, COUNT(*) AS n FROM wrong_notes WHERE user_id = :uid AND is_resolved = FALSE "
                     "GROUP BY eeg_state", uid=uid):
        by[r["eeg_state"]] = int(r["n"])
    mats = materials_map()
    return jsonify({"items": [wrong_public(w, mats) for w in items],
                    "counts": {"open": int(counts.get("o") or 0), "resolved": int(counts.get("r") or 0), "by_state": by}})


@bp.post("/api/wrongnote")
@login_required
def api_wrongnote_add():
    uid, b = current_uid(), request.get_json(silent=True) or {}
    mid, sid = b.get("material_id"), b.get("session_id")
    if mid is not None and (isinstance(mid, bool) or mid not in materials_map()):
        return err(400, "invalid", "존재하지 않는 자료입니다")
    if sid is not None:
        s = get_session(sid) if isinstance(sid, int) and not isinstance(sid, bool) else None
        if not s or s["user_id"] != uid:
            return err(400, "invalid", "존재하지 않는 세션입니다")
    nums = b.get("question_nums")
    if nums is None and b.get("question_num") is not None:
        nums = [b.get("question_num")]
    try:
        if nums is not None and not isinstance(nums, list):
            raise ValueError
        nums = sorted({int(n) for n in (nums or [])})
        if any(not 1 <= n <= 500 for n in nums):
            raise ValueError
    except (TypeError, ValueError):
        return err(400, "invalid", "문항 번호는 1~500 사이 숫자여야 합니다")
    if len(nums) > 100:
        return err(400, "invalid", "한 번에 100문항까지 등록할 수 있습니다")
    state = b.get("eeg_state") if b.get("eeg_state") in (*STATES, "unknown") else "unknown"
    try:
        attention = max(0, min(100, int(b.get("attention") or 0)))
    except (TypeError, ValueError):
        return err(400, "invalid", "집중지수는 0~100 사이 숫자여야 합니다")
    note = str(b.get("note") or "")[:300]
    created, t = [], now()
    with db.tx() as c:
        for q in nums or [None]:
            _, wid = db.execute("INSERT INTO wrong_notes (user_id, material_id, session_id, question_num, eeg_state, "
                                "attention, note, is_resolved, created_at) VALUES (:uid, :mid, :sid, :q, :st, :att, "
                                ":note, FALSE, :t)", conn=c, uid=uid, mid=mid, sid=sid, q=q, st=state, att=attention,
                                note=note, t=t)
            created.append(wid)
    return jsonify({"ok": True, "created": created}), 201


@bp.patch("/api/wrongnote/<int:wid>")
@login_required
def api_wrongnote_patch(wid):
    own_wrong_or_404(wid)
    b, sets = request.get_json(silent=True) or {}, {}
    if "is_resolved" in b:
        sets["is_resolved"] = bool(b["is_resolved"])
        sets["resolved_at"] = now() if sets["is_resolved"] else None
    if "note" in b:
        sets["note"] = str(b["note"] or "")[:300]
    if sets:
        db.execute(f"UPDATE wrong_notes SET {', '.join(f'{k} = :{k}' for k in sets)} WHERE wrongnote_id = :wid",
                   wid=wid, **sets)
    return jsonify({"ok": True, "item": wrong_public(own_wrong_or_404(wid))})


@bp.delete("/api/wrongnote/<int:wid>")
@login_required
def api_wrongnote_delete(wid):
    own_wrong_or_404(wid)
    db.execute("DELETE FROM wrong_notes WHERE wrongnote_id = :wid", wid=wid)
    return jsonify({"ok": True})
