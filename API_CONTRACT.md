# BrainLearn API 계약서 v1

프론트엔드(`templates/`, `static/`)는 이 문서의 스펙만 보고 동작한다.
`mock_server.py`가 이 계약을 그대로 구현한 목 서버이고, 실제 백엔드(`app.py`)는 같은 스펙으로 구현하면 프론트 수정 없이 교체된다.

---

## 0. 공통 규칙

| 항목 | 규칙 |
|---|---|
| 인증 | Flask 세션 쿠키. `/api/*`는 로그인 필수 |
| 미인증 | `401 {"ok": false, "error": "unauthorized", "msg": "로그인이 필요합니다"}` → 프론트가 `/login?next=<현재경로>`로 이동 |
| 에러 형식 | `{"ok": false, "error": "<코드>", "msg": "<사용자에게 보여줄 한국어 메시지>"}` |
| 시간(datetime) | 서버 로컬(KST) ISO 8601 문자열 `"2026-10-28T20:15:03"` |
| EEG 타임스탬프 | Unix epoch 초(float) |
| 퍼센트 값 | 0~100 숫자, 소수 첫째 자리까지 |

### 열거형

| 이름 | 값 |
|---|---|
| `state` | `focus`(집중) · `relax`(이완) · `drowsy`(졸음) · `unknown`(측정불가) |
| `rating` (자가평가) | `good`(집중 잘 됨) · `soso`(보통) · `bad`(집중 안 됨) |
| `difficulty` | `1` 기초 · `2` 중급 · `3` 심화 · `4` 고난도 |
| `level` (추천 난이도) | `easy` · `mid` · `hard` |

### 오답률 계산 (백엔드 책임)

```
wrong_rate = (total_count - correct_count) / total_count * 100   # 소수 1자리
accuracy   = correct_count / total_count * 100
```
여러 세션을 묶은 오답률은 **문항 수 가중 평균**: `Σ(오답 수) / Σ(전체 문항) * 100`

---

## 1. 페이지 (HTML)

| 경로 | 템플릿 | 로그인 |
|---|---|---|
| `/` | `index.html` | X |
| `/login` | `login.html` | X (로그인 상태면 `/dashboard`로) |
| `/register` | `register.html` | X |
| `/logout` | — (세션 삭제 후 `/login`) | — |
| `/dashboard` | `dashboard.html` | O |
| `/session` | `session.html` (`?material_id=` 선택) | O |
| `/report` | `report.html` (`?session_id=`, 없으면 최근 세션) | O |
| `/grade` | `grade.html` | O |
| `/wrongnote` | `wrongnote.html` | O |
| `/analysis` | `analysis.html` | O |
| `/coaching` | `coaching.html` | O |
| `/settings` | `settings.html` | O |
| `/welcome` | `welcome.html` (가입 직후 시작 가이드) | O |
| `/materials` | `materials.html` (`?category=` 선택) | O |
| `/history` | `history.html` (`?days= &category= &scored= &rating= &material_id=` 선택) | O |
| `/help` | `help.html` (도움말 · FAQ · 데이터 안내) | X (로그인 여부에 따라 상단 메뉴만 다름) |

페이지 라우트에서 미인증이면 `302 /login?next=<path>`.
모든 템플릿은 `base.html`(앱 레이아웃) 또는 `base_public.html`(공개 페이지)을 상속한다.

---

## 2. 인증

### `POST /login`
```json
// req  remember=true면 세션 쿠키 14일 유지
{ "username": "demo", "password": "demo1234", "remember": false }
// 200  redirect: 시작 가이드를 안 끝냈으면 "/welcome", 아니면 "/dashboard"
{ "ok": true, "user": { "user_id": 1, "username": "demo" }, "redirect": "/dashboard" }
// 401
{ "ok": false, "error": "invalid_credentials", "msg": "아이디 또는 비밀번호가 틀렸습니다" }
```

### `POST /register`
- 아이디: `^[a-zA-Z0-9_]{4,20}$`, 비밀번호: 8자 이상
```json
// 201 — 가입과 동시에 로그인 처리
{ "ok": true, "redirect": "/welcome" }
// 400 { "ok": false, "error": "invalid", "msg": "..." }
// 409 { "ok": false, "error": "duplicate", "msg": "이미 사용 중인 아이디입니다" }
```

### `GET /api/auth/check?username=xxx` (로그인 불필요)
```json
{ "available": true }
```

### `GET /api/me`  → `User`
```json
{
  "user_id": 1, "username": "demo", "created_at": "2026-10-01T12:00:00",
  "display_name": "민석",        // 화면 표시 이름 (빈 문자열이면 username 사용)
  "school": "서원고", "grade": 2,  // grade: 1|2|3|null
  "daily_goal_minutes": 60,       // 10~600
  "session_minutes": 30,          // 10~120, 데이터가 쌓이기 전 권장 세션 길이
  "onboarded": true               // 시작 가이드 완료 여부
}
```

### `PATCH /api/me`
위 필드 중 `display_name, school, grade, daily_goal_minutes, session_minutes, onboarded`를 부분 수정.
```json
// 200
{ "ok": true, "user": User }
// 400 { "ok": false, "error": "invalid", "msg": "하루 목표는 10~600분 사이로 입력하세요" }
```

### `DELETE /api/me` — 회원 탈퇴
```json
// req
{ "password": "..." }
// 200 — 계정 · 세션 · EEG 샘플 · 오답노트 · 모델 모두 삭제, 로그아웃
{ "ok": true }
// 403 { "ok": false, "error": "wrong_password", "msg": "비밀번호가 틀렸습니다" }
```

### `GET /api/export/sessions.csv`
로그인 사용자의 모든 종료 세션을 CSV(UTF-8 BOM)로 다운로드.
컬럼: 세션ID, 시작, 종료, 학습시간(분), 카테고리, 자료, 자가평가, 맞은개수, 전체문항, 오답률(%), 평균집중지수, 집중/이완/졸음 비율(%), 유효샘플, 메모

### `POST /api/me/password`
```json
// req
{ "current_password": "...", "new_password": "..." }
// 200 { "ok": true }
// 403 { "ok": false, "error": "wrong_password", "msg": "현재 비밀번호가 틀렸습니다" }
```

---

## 3. 시스템 / EEG

### `GET /api/system`
```json
{
  "mode": "live",                 // "live" | "mock"
  "version": "1.0.0",
  "eeg": { "connected": true, "source": "tgc", "poor_signal": 0 },   // source: "tgc" | "simulator" | "none"(서버에 헤드셋 없음 — §12 브리지)
  "simulator": { "available": false, "mode": null }                 // 시뮬레이터 지원 시 available=true
}
```

### 개발용 (목 서버 전용 — 운영 백엔드는 구현하지 않음, 프론트는 `/api/system`의 `simulator.available`로 노출 여부 판단)
- `POST /api/dev/seed` — 로그인 계정에 3주치 시연 기록 생성 (기록이 있으면 `409 not_empty`)
- `POST /api/dev/reset` — 모든 계정·기록 삭제 후 로그아웃

### `POST /api/dev/eeg` (시뮬레이터 지원 서버만, 아니면 404 · 로그인 필요 — 미로그인 401)
```json
// req  mode: "auto" | "focus" | "relax" | "drowsy" | "noise" | "off"
{ "mode": "focus" }
// 200
{ "ok": true, "mode": "focus" }
```

### Socket.IO 이벤트 `eeg_data` (서버 → 클라이언트, 약 1Hz)
`EegFrame`
```json
{
  "connected": true,
  "poorSignalLevel": 0,           // 0(최상) ~ 200(미착용)
  "attention": 72,
  "meditation": 55,
  "eegPower": {
    "delta": 120000, "theta": 45000, "lowAlpha": 12000, "highAlpha": 9000,
    "lowBeta": 8000, "highBeta": 7000, "lowGamma": 3000, "highGamma": 1500
  },
  "ruleState": "focus",           // rule-based 분류
  "mlState": "focus",             // 개인화 모델 예측 (모델 없으면 null)
  "stableState": "focus",         // 화면/코칭에 쓰는 확정 상태 (5초 안정화)
  "coachingMessage": "집중 상태 최고조! ...",   // stableState가 바뀔 때만 새 메시지
  "recommendation": "hard",       // level
  "sessionId": 42,                // 현재 기록 중인 세션 (없으면 null)
  "ts": 1793185203.12
}
```
`GET /api/eeg` → 최신 `EegFrame` 1개 (소켓 연결 전 초기값용)

### Socket.IO 이벤트 `model_updated`
```json
{ "user_id": 1, "cv_accuracy": 71.4, "trained_at": "2026-10-28T20:30:00" }
```
프론트는 자기 `user_id`일 때만 토스트를 띄운다.

---

## 4. 학습 자료

`Material`
```json
{
  "material_id": 3,
  "school": "서원고", "grade": 2, "subject": "영어", "textbook": "능률(오선영)",
  "unit": "3.Lets_Live_in_Harmony",
  "category": "최다빈출",
  "title": "3.Lets Live in Harmony01_능률오선영 영어Ⅰ 20문제 Q",
  "file_type": "pdf",             // "pdf" | "image" | "hwp"
  "difficulty": 2,
  "question_count": 20,           // 문항 수 (모르면 null) — 성적 입력 시 '전체 문항' 기본값
  "file_url": "/materials/file/3"
}
```

### `GET /api/materials?category=&q=`
각 자료에 **내 학습 통계** `stats`가 붙는다.
```json
{
  "items": [ { ...Material, "stats": {
      "sessions": 3, "minutes": 95.0, "last_studied_at": "2026-10-27T21:02:00",
      "avg_attention": 58.2,
      "last_score": Score,          // 가장 최근 채점 (없으면 null)
      "best_wrong_rate": 15.0,      // 최저 오답률 (없으면 null)
      "wrong_open": 2               // 이 자료의 미해결 오답 수
  } }, ... ],
  "categories": [ { "name": "본문학습", "count": 11, "difficulty": 1 }, ... ]
}
```

### `GET /api/materials/<id>` → `Material` (없으면 404)

### `GET /materials/file/<id>` → 파일 바이너리 (PDF는 `Content-Type: application/pdf`, inline)

### `GET /api/materials/recommend?limit=5`
```json
{
  "basis": "live",                // "live"(세션 중 실시간 EEG) | "history"(직전 세션 기반) | "first"(첫 학습)
  "state": "focus",
  "level": "hard",
  "reason": "집중 상태 최고조 — 고난도 도전 타이밍",
  "items": [
    { ...Material, "reason": "오답노트 3문항 복습 필요", "tag": "wrong" },   // tag: "wrong" | "state" | "review"
    { ...Material, "reason": "20시대 집중도 높음", "tag": "state" }
  ]
}
```
우선순위: 미해결 오답노트가 있는 자료 → 추천 난이도 자료(최근 5세션 제외) → 부족하면 복습 자료.

---

## 5. 학습 세션

`Score`
```json
{ "correct_count": 16, "total_count": 20, "wrong_count": 4, "wrong_rate": 20.0, "accuracy": 80.0 }
```

`SessionItem`
```json
{
  "session_id": 42,
  "material": { "material_id": 3, "title": "...", "category": "최다빈출", "difficulty": 2, "unit": "...", "question_count": 20 },   // 자유학습이면 null
  "started_at": "2026-10-28T19:30:00",
  "ended_at": "2026-10-28T20:05:12",
  "duration_seconds": 2112,
  "self_rating": "good",
  "notes": "",
  "score": Score,                 // 미입력이면 null
  "eeg": {
    "valid_samples": 1980,
    "avg_attention": 63.2,
    "focus_ratio": 48.1, "relax_ratio": 38.0, "drowsy_ratio": 13.9,
    "dominant_state": "focus"     // 데이터 없으면 "unknown"
  }
}
```

### `POST /api/session/start`
```json
// req (자유학습이면 material_id: null)
{ "material_id": 3 }
// 200
{ "session_id": 42, "started_at": "2026-10-28T19:30:00" }
// 409 — 이미 진행 중인 세션
{ "ok": false, "error": "already_active", "msg": "진행 중인 세션이 있습니다", "session_id": 41 }
```

### `GET /api/session/active`
```json
{ "active": false }
{ "active": true, "session_id": 42, "material_id": 3, "started_at": "...", "elapsed_seconds": 315 }
```
프론트는 `/session` 진입 시 이걸 확인해서 새로고침/재접속 후에도 세션을 이어간다.

### `POST /api/session/end`
```json
// req
{
  "self_rating": "good",          // 필수
  "correct_count": 16,            // 선택 — 문제를 안 풀었으면 둘 다 null
  "total_count": 20,
  "notes": "빈칸추론 약함"         // 선택, 500자
}
// 200
{
  "ok": true, "session_id": 42,
  "score": Score,                 // 미입력이면 null
  "labeled_samples": 1980,
  "model": { "retrain_queued": true }
}
// 400 { "ok": false, "error": "invalid_score", "msg": "맞은 개수는 전체 문항 수보다 클 수 없습니다" }
// 400 { "ok": false, "error": "no_active_session", "msg": "진행 중인 세션이 없습니다" }
```
검증: `self_rating` ∈ rating · 성적은 둘 다 있거나 둘 다 null · `1 ≤ total ≤ 500` · `0 ≤ correct ≤ total` · 정수

### `POST /api/session/cancel`
진행 중 세션을 **기록 없이 폐기** (세션 + EEG 샘플 삭제)
```json
{ "ok": true }
```

### `GET /api/sessions?limit=20&offset=0&days=&category=&material_id=&rating=&scored=`
```json
{ "items": [ SessionItem, ... ], "total": 37 }
```
종료된 세션만, 최신순. 필터(모두 선택):
`days`(최근 N일) · `category`(자료 유형, 자료 없는 세션은 `"자유 학습"`) · `material_id` · `rating`(good|soso|bad) · `scored`(`1` 성적 있음 / `0` 없음). `total`은 필터 적용 후 개수.

### `GET /api/session/<id>`
`SessionItem` + 상세 EEG
```json
{
  ...SessionItem,
  "eeg": {
    ...SessionItem.eeg,
    "total_samples": 2112,
    "avg_meditation": 51.0,
    "label_source": "ml",         // 상태 라벨 출처 "ml" | "rule"
    "by_state": {
      "focus":  { "count": 952, "ratio": 48.1, "avg_attention": 78.2 },
      "relax":  { "count": 752, "ratio": 38.0, "avg_attention": 52.0 },
      "drowsy": { "count": 276, "ratio": 13.9, "avg_attention": 28.5 }
    }
  }
}
```
다른 사용자 세션이면 404. **진행 중인 세션도 조회 가능**하다 (`ended_at: null`, `duration_seconds`는 현재까지 경과 시간) — 세션 페이지가 새로고침 후 통계를 복구할 때 사용.

### `GET /api/session/<id>/samples?max=600`
```json
{
  "items": [
    { "t": 0, "timestamp": 1793183400.0, "attention": 61, "meditation": 48,
      "poor_signal": 0, "state": "relax", "rule_label": "relax", "ml_label": null }
  ],
  "downsampled": true             // max 초과 시 균등 간격으로 줄임
}
```
`t` = 세션 시작 기준 경과 초. `state` = `ml_label ?? rule_label`.
`poor_signal ≥ 50` 샘플은 `state: "unknown"`.

### `PUT /api/session/<id>/score`
성적 나중에 입력/수정
```json
// req
{ "correct_count": 17, "total_count": 20 }
// 200
{ "ok": true, "score": Score }
```

### `DELETE /api/session/<id>/score` → `{ "ok": true }`
### `DELETE /api/session/<id>` → `{ "ok": true }` (세션·샘플 삭제, 연결된 오답노트는 `session_id = null`)

---

## 6. 성적 분석

### `GET /api/grades?days=0`  (`days=0` 전체 기간)
```json
{
  "summary": {
    "scored_sessions": 14,
    "total_questions": 270, "total_correct": 214,
    "avg_wrong_rate": 20.7,       // 가중 평균
    "recent_wrong_rate": 16.0,    // 최근 5회
    "prev_wrong_rate": 24.0,      // 그 이전 5회 (없으면 null)
    "best_category": "본문학습",   // 오답률 최저 (2세션 이상인 카테고리 중)
    "worst_category": "최상위"
  },
  "history": [                    // 채점된 세션, 오래된 순
    { "session_id": 12, "started_at": "...", "material_title": "...", "category": "최다빈출",
      "correct_count": 15, "total_count": 20, "wrong_rate": 25.0,
      "avg_attention": 58.1, "focus_ratio": 41.0, "self_rating": "soso", "dominant_state": "relax" }
  ],
  "by_category": [
    { "category": "최다빈출", "sessions": 5, "total_questions": 100, "correct": 78, "wrong_rate": 22.0, "avg_attention": 61.3 }
  ],
  "by_rating": {
    "good": { "sessions": 6, "wrong_rate": 14.2 },
    "soso": { "sessions": 5, "wrong_rate": 22.0 },
    "bad":  { "sessions": 3, "wrong_rate": 35.0 }     // 해당 세션 없으면 null
  },
  "by_state": {                   // 세션 dominant_state 기준
    "focus":  { "sessions": 6, "wrong_rate": 13.0 },
    "relax":  { "sessions": 5, "wrong_rate": 24.0 },
    "drowsy": null
  },
  "correlation": {                // 평균 집중도(x) vs 오답률(y), 채점 세션 3개 이상일 때
    "n": 14, "r": -0.62, "slope": -0.41, "intercept": 46.3
  }
}
```

---

## 7. 오답노트

`WrongNote`
```json
{
  "wrongnote_id": 7,
  "material": { "material_id": 3, "title": "...", "category": "최다빈출", "unit": "..." },   // null 가능
  "session_id": 42,               // null 가능
  "question_num": 12,             // null 가능
  "eeg_state": "drowsy",          // 오답 당시 상태 (state)
  "attention": 31,                // 0이면 미기록
  "note": "관계대명사 what",
  "is_resolved": false,
  "created_at": "...", "resolved_at": null
}
```

### `GET /api/wrongnote?status=open`  (`open` | `resolved` | `all`)
```json
{
  "items": [ WrongNote, ... ],
  "counts": { "open": 9, "resolved": 4, "by_state": { "focus": 3, "relax": 2, "drowsy": 4, "unknown": 0 } }
}
```
`by_state`는 미해결 기준.

### `POST /api/wrongnote`
```json
// req — question_nums로 여러 문항을 한 번에 등록 가능
{
  "material_id": 3, "session_id": 42,
  "question_nums": [3, 7, 12],    // 비우면 문항 번호 없이 1건
  "eeg_state": "drowsy", "attention": 31, "note": ""
}
// 201
{ "ok": true, "created": [7, 8, 9] }
```

### `PATCH /api/wrongnote/<id>`
```json
{ "is_resolved": true }           // 또는 { "note": "..." }
// 200 { "ok": true, "item": WrongNote }
```

### `DELETE /api/wrongnote/<id>` → `{ "ok": true }`

---

## 8. 학습 분석

### `GET /api/analysis/overview?days=7`  (`7` | `30` | `90`)
```json
{
  "range": { "from": "2026-10-22", "to": "2026-10-28", "days": 7 },
  "kpi": { "sessions": 9, "minutes": 284.5, "avg_attention": 61.2, "focus_ratio": 44.0, "avg_wrong_rate": 19.5 },
  "daily": [
    { "date": "2026-10-22", "weekday": "목", "sessions": 1, "minutes": 32.0, "avg_attention": 58.2, "wrong_rate": 25.0 }
  ],                              // days개, 학습 없는 날은 sessions 0 · 나머지 null
  "hourly": [
    { "hour": 0, "avg_attention": null, "samples": 0 }
  ],                              // 항상 24개
  "states": { "focus": 44.0, "relax": 39.5, "drowsy": 16.5 },   // 유효 샘플 기준 비율
  "categories": [
    { "category": "최다빈출", "sessions": 3, "minutes": 95.0, "avg_attention": 63.0, "wrong_rate": 21.0 }
  ]
}
```

---

## 9. 대시보드

### `GET /api/dashboard`
```json
{
  "stats": {
    "total_sessions": 37, "total_minutes": 1180.5, "today_minutes": 42.0,
    "avg_attention": 61.8, "streak_days": 4,
    "avg_wrong_rate": 20.7, "scored_sessions": 14, "wrongnote_open": 9,
    "daily_goal_minutes": 60, "today_sessions": 1
  },
  "today": {                      // 오늘 마지막 세션 (없으면 null)
    "session_id": 42,
    "samples": [ { "t": 0, "attention": 61, "state": "relax" } ]   // 최대 120개로 다운샘플
  },
  "recent": [ SessionItem, ... ], // 최근 5개
  "weekly": [ ...analysis.daily 7일 ],
  "model": ModelStatus
}
```

---

## 10. 개인화 모델

`ModelStatus`
```json
{
  "active": {                     // 학습된 모델 없으면 null
    "trained_at": "2026-10-27T21:10:00",
    "sessions": 18, "samples": 31200,
    "cv_accuracy": 68.4,          // 세션 단위 교차검증 정확도 — 화면의 "검증 정확도"
    "classes": ["focus", "relax", "drowsy"],
    "window_accuracy": 54.1,      // 10초 윈도우 단위 정확도 (참고용, 없으면 null)
    "baseline_accuracy": 50.0,    // 다수 클래스 기준선 = 항상 같은 답을 할 때의 정확도 (없으면 null)
    "min_accuracy": 50,           // 실시간 적용 기준 (서버 설정 ML_MIN_ACCURACY)
    "in_use": true,               // 지금 실시간 상태(mlState)에 이 모델을 쓰는지
    "reason": null                // in_use=false 인 이유 (한국어 문장) — in_use=true 면 null
  },
  "importance": [ { "feature": "theta_beta_ratio", "label": "θ/β 비율", "value": 0.21 } ],  // 합 1.0, 내림차순
  "progress": {
    "labeled_sessions": 18, "required_sessions": 6,
    "ratings": { "good": 7, "soso": 6, "bad": 5 },
    "ready": true,                // 학습 조건 충족 여부
    "message": "모델이 활성화되어 있습니다"
  },
  "training": false               // 지금 재학습 중인지
}
```
학습 조건(백엔드 정책, 프론트는 `progress`만 표시): 자가평가 세션 6개 이상 + 평가 종류 2가지 이상.
라벨 신뢰도(백엔드 정책, 도움말에 안내됨): 자가평가와 오답률이 어긋나는 세션(예: "집중됨"인데 오답률이 높음)은 학습 가중치를 낮춘다.
실시간 적용 조건(백엔드 정책): `cv_accuracy ≥ min_accuracy` 이고 `cv_accuracy > baseline_accuracy` 일 때만 `mlState`를 쓴다. 아니면 기본 규칙 분류를 쓰고 `in_use=false`, `reason`에 이유를 넣는다.
`cv_accuracy` 정의: 세션을 통째로 빼는 GroupKFold(세션 10개 이하면 세션 하나씩 빼는 LOSO, 그 이상은 5폴드)에서, 빠진 세션의 10초 윈도우 예측 확률을 평균해 고른 상태가 그 세션의 자가평가(good→focus, soso→relax, bad→drowsy)와 일치한 비율.

### `GET /api/model` → `ModelStatus`
### `POST /api/model/retrain` → `202 { "ok": true }` | `400 { "ok": false, "error": "not_ready", "msg": "..." }`

---

## 11. AI 코칭

### `GET /api/coaching`
```json
{
  "tone": "positive",             // "positive" | "neutral" | "caution" | "first"
  "headline": "어제보다 오답률이 8%p 줄었어요",
  "message": "최근 5회 평균 오답률 16%로 ...",
  "best_hour": 20,                // 집중도 최고 시간대 (데이터 부족 시 null)
  "recommended_minutes": 30,      // 권장 세션 길이
  "tips": [
    { "type": "positive", "icon": "trend", "title": "...", "desc": "..." }   // type: positive|info|caution
  ],
  "plan": [
    { "step": 1, "title": "오답노트 3문항 복습", "desc": "...", "done": false,
      "action": { "label": "오답노트 열기", "href": "/wrongnote" } }        // action null 가능
  ]
}
```
아이콘 키: `trend`, `clock`, `target`, `brain`, `coffee`, `book`, `alert`, `star`, `flame`

---

## 12. 클라우드 배포 시 EEG 경로 — EEG 브리지

서버를 AWS 등 외부에 올리면 서버가 학생 PC의 ThinkGear Connector(`localhost:13854`)에 닿을 수 없다.
그래서 학생 PC에서 도는 **브리지(`eeg/bridge_client.py`)**가 EEG를 서버로 밀어 넣는다. 로컬 실행(서버 PC = 헤드셋 PC)에서는 필요 없다.

```
MindWave2 ─BT→ ThinkGear Connector(학생 PC) ─TCP→ eeg/bridge_client.py(학생 PC) ─Socket.IO eeg_push→ 서버 ─eeg_data→ 브라우저
```

| 항목 | 규칙 |
|---|---|
| 서버 설정 | `.env` 에 `EEG_SOURCE=none` (서버에 헤드셋 직접 연결 없음). `tgc`/`simulator` 서버도 브리지를 같이 받는다 |
| 브리지 인증 | 설정 페이지에서 발급하는 **개인 기기 토큰** (아래 API). DB에는 sha256 해시만 저장, 사용자당 1개, 재발급하면 이전 토큰 무효 |
| 브리지 → 서버 | Socket.IO 연결 시 `auth: { "token": "..." }` (또는 `Authorization: Bearer <token>` 헤더) → 서버가 `bridge_ack` 응답. 이후 이벤트 `eeg_push` 로 TGC 원본 JSON 패킷을 그대로 보냄. 토큰이 틀리면 연결 거부 |
| 서버 처리 | 토큰으로 user_id 식별 → **그 사용자 전용 채널**에서 분류·안정화·코칭 → 그 사용자의 활성 세션에 1Hz 저장 |
| 서버 → 브라우저 | `eeg_data`(EegFrame)를 **사용자별 room**(`user:<id>`)에만 emit. 브리지 사용자는 서버 로컬 장비 프레임을 받지 않는다 |
| 끊김 | 브리지가 끊기면 그 사용자에게 `connected: false` 프레임("브리지 연결이 끊겼어요…")을 보내고, 브리지는 5초마다 TGC·서버 양쪽에 재연결한다. 서버가 켜져 있는 동안 한 번이라도 브리지를 쓴 사용자는 계속 브리지 사용자로 남는다(로컬 장비가 그 사용자 세션에 기록하지 않음). 토큰을 무효화하면 일반 사용자로 돌아간다 |

### `GET /api/device/token`
```json
{ "issued": true, "created_at": "2026-11-09T15:41:38", "last_seen": "2026-11-09T15:50:02", "connected": true }
```
`last_seen`: 브리지가 마지막으로 패킷을 보낸 시각(1분 단위 갱신, 없으면 null) · `connected`: 지금 브리지가 접속해 있는지

### `POST /api/device/token` — 발급 (재발급 포함)
```json
// 201 — token 원문은 이 응답에서만 볼 수 있다
{ "ok": true, "token": "bl_…", "issued": true, "created_at": "...", "last_seen": null, "connected": false }
```

### `DELETE /api/device/token` — 무효화 (접속 중인 브리지는 즉시 끊김, 재발급 때도 이전 브리지는 끊김) → `{ "ok": true }`

프론트엔드는 어느 방식이든 `eeg_data` 이벤트만 받으므로 세션·리포트 화면은 변경이 없다.
이 구조로 데모의 "EEG 상태가 전역 변수 하나 → 사용자 1명만 가능" 문제도 해결된다 (로컬 장비 1채널 + 사용자별 브리지 채널).

---

## 13. 변경 이력 (데모 대비)

| 데모 | v1 | 이유 |
|---|---|---|
| `cognitiveState` | `ruleState` | 의미 명확화 |
| `/api/sessions/recent` | `/api/sessions` (+페이지네이션) | |
| `/api/dashboard/stats`, `/timeline` | `/api/dashboard` 하나로 통합 | 왕복 횟수 감소 |
| `/api/analysis/weekly`, `/pattern` | `/api/analysis/overview` | 기간 선택 지원 |
| `/api/coaching/summary` | `/api/coaching` | 플랜·팁 포함 |
| `/api/model/info` | `/api/model` | `cv_accuracy`만 노출 (학습 데이터 자기채점 정확도 제거) |
| 성적 없음 | `score` 필드, `/api/grades`, `PUT .../score` | 오답률 기능 |
| 오답노트 해결만 | `PATCH`(해결/되돌리기/메모), `DELETE`, 다중 문항 등록 | |
| — | `/api/session/cancel`, `/api/session/active` 확장 | 새로고침 시 세션 복구, 기록 없이 종료 |
| — | `/api/system`, `/api/dev/eeg` | 헤드셋 없이 개발·시연 |
| `/api/me` (아이디만) | 프로필 필드 + `PATCH` / `DELETE` | 시작 가이드, 목표, 탈퇴 |
| — | `/api/export/sessions.csv` | 데이터 내보내기 |
| 자료 목록만 | 자료별 `stats` | 학습 자료 페이지 |
| — | `/welcome` `/materials` `/history` `/help` 페이지 | 신규 사용자 흐름, 자료·기록 허브, 도움말 |
| `ModelStatus.active` 기본 필드만 | + `window_accuracy` `baseline_accuracy` `min_accuracy` `in_use` `reason` (2026-11-09) | 모델이 실시간에 쓰이는지와 그 이유를 화면에 표시 |
| §12 설계 메모만 | `GET/POST/DELETE /api/device/token` + Socket.IO `eeg_push` 구현 (2026-11-09) | 클라우드 배포용 EEG 브리지 |
| 성적 분석 `category: "기타"` | 자료 없는 세션은 다른 API 와 같이 `"자유 학습"` (2026-11-09) | 표기 통일 |
