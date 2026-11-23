"""성적 분석 · 학습 분석 · 대시보드 · AI 코칭 · CSV 내보내기  (계약서 §2, §6, §8, §9, §11)"""
import csv
import io
import math
import statistics
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from flask import Blueprint, Response, jsonify, request

import db
from auth import current_uid, current_user, login_required
from ml import train as ml_train
from services import (RATING_KO, STATES, WEEKDAY_KO, cat_key, downsample, duration_seconds, eeg_summaries, iso,
                      make_score, materials_map, minutes_of, now, r1, session_items, session_samples, user_sessions,
                      weighted_attention, weighted_wrong, hourly_merge)

bp = Blueprint("analytics", __name__)


def pearson(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    if not sxx or not syy:
        return None
    slope = sxy / sxx
    return {"n": n, "r": round(sxy / math.sqrt(sxx * syy), 2), "slope": round(slope, 3),
            "intercept": round(my - slope * mx, 2)}


def streak(sessions):
    days = {s["started_at"].date() for s in sessions}
    d, n = date.today(), 0
    if d not in days:
        d -= timedelta(days=1)
    while d in days:
        n += 1
        d -= timedelta(days=1)
    return n


def daily_rows(sessions, sums, days):
    today = date.today()
    by_day = defaultdict(list)
    for s in sessions:
        by_day[s["started_at"].date()].append(s)
    rows = []
    for i in range(days - 1, -1, -1):
        d = today - timedelta(days=i)
        arr = by_day.get(d, [])
        rows.append({
            "date": d.isoformat(), "weekday": WEEKDAY_KO[d.weekday()], "sessions": len(arr),
            "minutes": minutes_of(arr),
            "avg_attention": weighted_attention([sums[s["session_id"]] for s in arr]),
            "wrong_rate": weighted_wrong([s for s in arr if s["total_count"]]),
        })
    return rows


# ─── 성적 분석 ───────────────────────────────────────────────────────
@bp.get("/api/grades")
@login_required
def api_grades():
    days = request.args.get("days", 0, type=int)
    extra, params = " AND total_count IS NOT NULL", {}
    if days and days > 0:
        extra += " AND started_at >= :cut"
        params["cut"] = now() - timedelta(days=days)
    sessions = user_sessions(current_uid(), extra_where=extra, **params)
    sums = eeg_summaries(sessions)
    mats = materials_map()
    chrono = list(reversed(sessions))
    history = []
    for s in chrono:
        e, m = sums[s["session_id"]], mats.get(s["material_id"])
        sc = make_score(s["correct_count"], s["total_count"])
        history.append({"session_id": s["session_id"], "started_at": iso(s["started_at"]),
                        "material_title": m["title"] if m else "자유 학습", "category": m["category"] if m else "자유 학습",
                        "correct_count": sc["correct_count"], "total_count": sc["total_count"],
                        "wrong_rate": sc["wrong_rate"], "avg_attention": e["avg_attention"],
                        "focus_ratio": e["focus_ratio"], "self_rating": s["self_rating"],
                        "dominant_state": e["dominant_state"]})
    by_cat = defaultdict(list)
    for s in sessions:
        m = mats.get(s["material_id"])
        by_cat[m["category"] if m else "자유 학습"].append(s)
    cats = []
    for c in sorted(by_cat, key=cat_key):
        arr = by_cat[c]
        atts = [sums[s["session_id"]]["avg_attention"] for s in arr]
        atts = [a for a in atts if a is not None]
        cats.append({"category": c, "sessions": len(arr), "total_questions": sum(s["total_count"] for s in arr),
                     "correct": sum(s["correct_count"] for s in arr), "wrong_rate": weighted_wrong(arr),
                     "avg_attention": r1(statistics.fmean(atts)) if atts else None})

    def group(keyfn, keys):
        out = {}
        for k in keys:
            arr = [s for s in sessions if keyfn(s) == k]
            out[k] = {"sessions": len(arr), "wrong_rate": weighted_wrong(arr)} if arr else None
        return out

    eligible = [c for c in cats if c["sessions"] >= 2]
    recent, prev = chrono[-5:], chrono[-10:-5]
    pts = [(h["avg_attention"], h["wrong_rate"]) for h in history if h["avg_attention"] is not None]
    return jsonify({
        "summary": {
            "scored_sessions": len(sessions),
            "total_questions": sum(s["total_count"] for s in sessions),
            "total_correct": sum(s["correct_count"] for s in sessions),
            "avg_wrong_rate": weighted_wrong(sessions),
            "recent_wrong_rate": weighted_wrong(recent),
            "prev_wrong_rate": weighted_wrong(prev) if prev else None,
            "best_category": min(eligible, key=lambda c: c["wrong_rate"])["category"] if eligible else None,
            "worst_category": max(eligible, key=lambda c: c["wrong_rate"])["category"] if eligible else None,
        },
        "history": history, "by_category": cats,
        "by_rating": group(lambda s: s["self_rating"], ("good", "soso", "bad")),
        "by_state": group(lambda s: sums[s["session_id"]]["dominant_state"], STATES),
        "correlation": pearson([p[0] for p in pts], [p[1] for p in pts]),
    })


# ─── 학습 분석 ───────────────────────────────────────────────────────
@bp.get("/api/analysis/overview")
@login_required
def api_analysis():
    days = request.args.get("days", 7, type=int)
    days = days if days in (7, 30, 90) else 7
    cut = datetime.combine(date.today() - timedelta(days=days - 1), datetime.min.time())
    sessions = user_sessions(current_uid(), extra_where=" AND started_at >= :cut", cut=cut)
    sums = eeg_summaries(sessions)
    es = [sums[s["session_id"]] for s in sessions]
    hourly = hourly_merge(es)
    st_counts = Counter()
    for e in es:
        for st in STATES:
            st_counts[st] += e["by_state"][st]["count"]
    vsum = sum(st_counts.values())
    mats = materials_map()
    cats = defaultdict(list)
    for s in sessions:
        m = mats.get(s["material_id"])
        cats[m["category"] if m else "자유 학습"].append(s)
    cat_rows = []
    for c, arr in sorted(cats.items(), key=lambda kv: (-len(kv[1]), cat_key(kv[0]))):
        cat_rows.append({"category": c, "sessions": len(arr), "minutes": minutes_of(arr),
                         "avg_attention": weighted_attention([sums[s["session_id"]] for s in arr]),
                         "wrong_rate": weighted_wrong([s for s in arr if s["total_count"]])})
    return jsonify({
        "range": {"from": cut.date().isoformat(), "to": date.today().isoformat(), "days": days},
        "kpi": {"sessions": len(sessions), "minutes": minutes_of(sessions), "avg_attention": weighted_attention(es),
                "focus_ratio": r1(st_counts["focus"] / vsum * 100) if vsum else None,
                "avg_wrong_rate": weighted_wrong([s for s in sessions if s["total_count"]])},
        "daily": daily_rows(sessions, sums, days),
        "hourly": [{"hour": h, "avg_attention": r1(hourly[h][0] / hourly[h][1]) if hourly[h][1] else None,
                    "samples": int(hourly[h][1])} for h in range(24)],
        "states": {st: (r1(st_counts[st] / vsum * 100) if vsum else None) for st in STATES},
        "categories": cat_rows,
    })


# ─── 대시보드 ────────────────────────────────────────────────────────
@bp.get("/api/dashboard")
@login_required
def api_dashboard():
    u = current_user()
    uid = u["user_id"]
    sessions = user_sessions(uid)
    sums = eeg_summaries(sessions)
    es = [sums[s["session_id"]] for s in sessions]
    scored = [s for s in sessions if s["total_count"]]
    today = date.today()
    today_sess = [s for s in sessions if s["started_at"].date() == today]
    tl = None
    if today_sess:
        t = today_sess[0]
        items, _ = downsample(session_samples(t["session_id"]), 120, t["started_at"].timestamp())
        tl = {"session_id": t["session_id"],
              "samples": [{"t": x["t"], "attention": x["attention"], "state": x["state"]} for x in items]}
    week_cut = datetime.combine(today - timedelta(days=6), datetime.min.time())
    wopen = db.scalar("SELECT COUNT(*) FROM wrong_notes WHERE user_id = :uid AND is_resolved = FALSE", uid=uid)
    return jsonify({
        "stats": {
            "total_sessions": len(sessions), "total_minutes": minutes_of(sessions),
            "today_minutes": minutes_of(today_sess), "avg_attention": weighted_attention(es),
            "streak_days": streak(sessions), "avg_wrong_rate": weighted_wrong(scored), "scored_sessions": len(scored),
            "wrongnote_open": int(wopen or 0), "daily_goal_minutes": int(u["daily_goal_minutes"]),
            "today_sessions": len(today_sess),
        },
        "today": tl,
        "recent": session_items(sessions[:5]),
        "weekly": daily_rows([s for s in sessions if s["started_at"] >= week_cut], sums, 7),
        "model": ml_train.model_status(uid),
    })


# ─── AI 코칭 ─────────────────────────────────────────────────────────
@bp.get("/api/coaching")
@login_required
def api_coaching():
    u = current_user()
    uid = u["user_id"]
    sessions = user_sessions(uid)
    sums = eeg_summaries(sessions)
    es = [sums[s["session_id"]] for s in sessions]
    chrono = list(reversed([s for s in sessions if s["total_count"]]))
    recent = weighted_wrong(chrono[-5:])
    prev = weighted_wrong(chrono[-10:-5]) if len(chrono) > 5 else None
    avg_att = weighted_attention(es)
    hourly = hourly_merge(es)
    best_hour = max((h for h in hourly if hourly[h][1] >= 300), key=lambda h: hourly[h][0] / hourly[h][1], default=None)
    open_wrong = db.rows("SELECT eeg_state FROM wrong_notes WHERE user_id = :uid AND is_resolved = FALSE", uid=uid)
    drowsy_wrong = sum(1 for w in open_wrong if w["eeg_state"] == "drowsy")
    good_len = [duration_seconds(s) / 60 for s in sessions if s["self_rating"] == "good"]
    rec_min = int(round(statistics.median(good_len) / 5) * 5) if len(good_len) >= 3 else int(u["session_minutes"])
    rec_min = max(10, min(120, rec_min))
    today_done = any(s["started_at"].date() == date.today() for s in sessions)
    days_streak = streak(sessions)

    if not sessions:
        tone, head = "first", "첫 학습을 시작해볼까요?"
        msg = "헤드셋을 착용하고 첫 세션을 완료하면, 뇌파 데이터가 쌓일수록 코칭이 정확해집니다."
    elif recent is not None and prev is not None and prev - recent >= 3:
        tone, head = "positive", f"최근 오답률이 {r1(prev - recent)}%p 줄었어요"
        msg = f"최근 5회 평균 오답률 {recent}%로 이전 5회({prev}%)보다 좋아졌습니다. 지금 학습 패턴을 유지하세요."
    elif recent is not None and prev is not None and recent - prev >= 3:
        tone, head = "caution", f"최근 오답률이 {r1(recent - prev)}%p 올랐어요"
        msg = f"최근 5회 평균 오답률 {recent}% — 세션 길이를 줄이고 집중도가 높은 시간대에 문제 풀이를 배치해보세요."
    else:
        tone, head = "neutral", "꾸준히 잘하고 있어요"
        parts = [f"평균 집중도 {avg_att}" if avg_att is not None else None,
                 f"최근 오답률 {recent}%" if recent is not None else None]
        parts = [x for x in parts if x]
        msg = (", ".join(parts) + "로 안정적인 흐름입니다.") if parts else "세션을 마칠 때 맞은 개수를 입력하면 오답률 코칭이 시작돼요."

    tips = []
    if best_hour is not None:
        tips.append({"type": "info", "icon": "clock", "title": f"{best_hour}시대에 집중이 가장 잘 돼요",
                     "desc": f"{best_hour}시대 평균 집중도가 가장 높습니다. 고난도 자료를 이 시간에 배치하세요."})
    if drowsy_wrong >= 2:
        tips.append({"type": "caution", "icon": "coffee", "title": f"졸음 상태 오답 {drowsy_wrong}문항",
                     "desc": "졸린 상태에서 틀린 문제는 컨디션이 좋을 때 다시 풀면 맞힐 가능성이 높아요."})
    tips.append({"type": "positive", "icon": "clock", "title": f"권장 세션 길이 {rec_min}분",
                 "desc": "'집중 잘 됐어요'로 평가한 세션들의 중간 길이입니다." if len(good_len) >= 3
                 else "설정한 세션 길이입니다. '집중 잘 됐어요' 세션이 3개 쌓이면 내 기록으로 바뀌어요."})
    if days_streak >= 3:
        tips.append({"type": "positive", "icon": "flame", "title": f"{days_streak}일 연속 학습 중",
                     "desc": "꾸준함이 집중력 향상의 가장 큰 변수예요."})

    plan = []
    if open_wrong:
        plan.append({"title": f"오답노트 {len(open_wrong)}문항 중 {min(3, len(open_wrong))}문항 복습",
                     "desc": "졸음 상태 오답부터 다시 풀어보세요.",
                     "done": False, "action": {"label": "오답노트 열기", "href": "/wrongnote"}})
    plan.append({"title": f"{rec_min}분 학습 세션 1회", "desc": "추천 자료로 세션을 시작하고 끝나면 맞은 개수를 입력하세요.",
                 "done": today_done, "action": {"label": "학습 시작", "href": "/session"}})
    plan.append({"title": "세션 리포트 확인", "desc": "집중 골든타임과 오답률을 확인하고 다음 전략을 정하세요.",
                 "done": False, "action": {"label": "리포트 보기", "href": "/report"}})
    for i, p in enumerate(plan, 1):
        p["step"] = i
    return jsonify({"tone": tone, "headline": head, "message": msg, "best_hour": best_hour,
                    "recommended_minutes": rec_min, "tips": tips[:4], "plan": plan})


# ─── CSV 내보내기 ────────────────────────────────────────────────────
@bp.get("/api/export/sessions.csv")
@login_required
def api_export():
    sessions = list(reversed(user_sessions(current_uid())))
    items = session_items(sessions)
    buf = io.StringIO()
    buf.write("﻿")  # 엑셀 한글 깨짐 방지
    w = csv.writer(buf)
    w.writerow(["세션ID", "시작", "종료", "학습시간(분)", "카테고리", "자료", "자가평가", "맞은개수", "전체문항", "오답률(%)",
                "평균집중지수", "집중비율(%)", "이완비율(%)", "졸음비율(%)", "유효샘플", "메모"])
    for s, it in zip(sessions, items):
        sc, e, m = it["score"], it["eeg"], it["material"]
        w.writerow([s["session_id"], it["started_at"], it["ended_at"], round(it["duration_seconds"] / 60, 1),
                    m["category"] if m else "", m["title"] if m else "자유 학습", RATING_KO.get(s["self_rating"], ""),
                    sc["correct_count"] if sc else "", sc["total_count"] if sc else "", sc["wrong_rate"] if sc else "",
                    e["avg_attention"] if e["avg_attention"] is not None else "", e["focus_ratio"], e["relax_ratio"],
                    e["drowsy_ratio"], e["valid_samples"], s["notes"] or ""])
    fname = f"brainlearn_sessions_{date.today().isoformat()}.csv"
    return Response(buf.getvalue().encode("utf-8"), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={fname}"})
