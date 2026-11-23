# BrainLearn 백엔드 개발 지침서

> 프론트엔드는 완성돼 있다. 백엔드는 **`API_CONTRACT.md`를 그대로 구현**하면 프론트 수정 없이 붙는다.
> 완성 기준은 하나다: **`python backend_handoff/contract_test.py` 가 전부 통과하면 연동 끝.**

---

## 0. 이 폴더에 있는 것

| 파일 | 용도 |
|---|---|
| `../API_CONTRACT.md` | 모든 엔드포인트·요청·응답 형식. **이게 법이다.** |
| `../mock_server.py` | 계약서를 실제로 구현한 참고 코드 (메모리 저장 + EEG 시뮬레이터). 응답이 헷갈리면 이걸 돌려서 비교 |
| `schema.sql` | MySQL 테이블 정의 |
| `seed_materials.sql` | 학습 자료 22개 시드 (`tools/gen_seed_materials.py`로 생성) |
| `DB_SETUP.md` | 팀원 PC에 DB 만드는 순서 (설치 → schema → 시드 → .env) |
| `../legacy_v1/` | 예전 백엔드 (헤드셋 연결 동작 확인됨). 재사용할 부분은 `legacy_v1/REUSE_NOTES.md` |
| `contract_test.py` | 내 서버가 계약을 지키는지 자동 검사 |
| `BACKEND_GUIDE.md` | 이 문서 |

---

## 1. 기술 스택 (확정)

| 영역 | 사용 | 이유 |
|---|---|---|
| 웹 | **Flask 3** + Jinja 템플릿 | 프론트가 Flask 템플릿(`url_for`)과 세션 쿠키 위에 만들어져 있음 |
| 실시간 | **Flask-SocketIO 5** (`async_mode="threading"`) | 프론트가 Socket.IO 4 클라이언트 사용 |
| DB | **MySQL 8** + SQLAlchemy 2 + PyMySQL | 기존 데모와 동일 |
| ML | **LightGBM** + scikit-learn + numpy/pandas | 기존 데모와 동일, 세션 단위 교차검증은 sklearn |
| 비밀번호 | bcrypt (또는 werkzeug.security) | 예전(v1) DB에서 옮긴 계정은 bcrypt(`$2b$`)와 werkzeug scrypt(`scrypt:`) 해시가 섞여 있다. 로그인 검증은 둘 다 받아야 하고, 비밀번호가 `!`인 계정은 로그인 불가 |
| 설정 | 환경변수 (`DB_URL`, `SECRET_KEY`, `TGC_HOST`, `TGC_PORT`) | 비밀번호를 코드에 하드코딩하지 않는다 |

**하지 말 것**: FastAPI·Spring·Express로 바꾸기, JWT 인증, 프론트를 React로 다시 짜기. 전부 프론트 재작업이 필요하다.

---

## 2. 폴더 구조

`templates/`와 `static/`은 **절대 이동·수정하지 않는다.** 백엔드 파일만 추가한다.

```
BrainLearn/
├── app.py                  # Flask 앱 생성, 블루프린트 등록, SocketIO, 실행
├── config.py               # 환경변수 읽기
├── db.py                   # SQLAlchemy 엔진/세션, 모델(schema.sql과 동일)
├── auth.py                 # 로그인·가입·login_required·/api/me
├── api/
│   ├── materials.py        # /api/materials*, /materials/file/<id>
│   ├── sessions.py         # /api/session*, /api/sessions
│   ├── analytics.py        # /api/grades, /api/analysis/overview, /api/dashboard, /api/coaching
│   ├── wrongnote.py        # /api/wrongnote*
│   └── model.py            # /api/model*
├── api/device.py           # EEG 브리지 기기 토큰 (/api/device/token)
├── eeg/
│   ├── reader.py           # ThinkGear Connector(TCP 13854) 리더 스레드
│   ├── simulator.py        # 헤드셋 없이 시연할 때 쓰는 가짜 뇌파 (같은 파이프라인을 탄다)
│   ├── pipeline.py         # 채널(로컬 1 + 사용자별 브리지) · 분류 · 5초 안정화 · 코칭 · 1Hz 저장 · emit
│   └── bridge_client.py    # 클라우드 배포 시 학생 PC에서 도는 브리지 (TGC → 서버 eeg_push)
├── ml/
│   ├── features.py         # 10초 윈도우 + 맥락 피처 (WindowStream — 학습·실시간 공용)
│   ├── train.py            # 소프트 라벨 · 세션 단위 GroupKFold 교차검증 · 학습
│   ├── predict.py          # 모델 로드 · 적용 게이트 · 확률 스무딩
│   └── evaluate.py         # 오프라인 평가 CLI (발표용 숫자: python -m ml.evaluate --user 아이디)
├── tests/                  # 단위 테스트 (DB 없이 실행: python -m pytest -q)
├── models/                 # 학습된 모델 .pkl (git 제외)
├── templates/  static/     # ← 프론트엔드 (건드리지 않음)
└── mock_server.py  API_CONTRACT.md  backend_handoff/
```

블루프린트를 쓰면 endpoint 이름 앞에 블루프린트 이름이 붙는다(`pages.dashboard`). **페이지 라우트는 블루프린트 없이 `app`에 직접 등록**해서 이름을 아래 표와 똑같이 맞춘다. API는 블루프린트로 나눠도 된다(프론트는 URL만 씀).

---

## 3. ⚠️ 가장 많이 틀리는 7가지

### ① 페이지 endpoint 이름 — 틀리면 모든 페이지가 500
템플릿이 `url_for('이름')`으로 링크를 만든다. 함수 이름(=endpoint)을 정확히 이렇게 짓는다.

| URL | endpoint 이름 | 로그인 | 템플릿 |
|---|---|---|---|
| `/` | `index` | X | `index.html` (`logged_in` 변수 전달) |
| `/login` | `login` | X | `login.html` |
| `/register` | `register` | X | `register.html` |
| `/logout` | `logout` | — | (세션 삭제 → `/login`) |
| `/help` | `help_page` | X | `help.html` (`logged_in` 변수 전달) |
| `/dashboard` | `dashboard` | O | `dashboard.html` |
| `/session` | `session_page` | O | `session.html` |
| `/report` | `report` | O | `report.html` |
| `/materials` | `materials` | O | `materials.html` |
| `/history` | `history` | O | `history.html` |
| `/wrongnote` | `wrongnote` | O | `wrongnote.html` |
| `/grade` | `grade` | O | `grade.html` |
| `/analysis` | `analysis` | O | `analysis.html` |
| `/coaching` | `coaching` | O | `coaching.html` |
| `/settings` | `settings` | O | `settings.html` |
| `/welcome` | `welcome` | O | `welcome.html` |

`/session` 함수를 `session`이라고 지으면 Flask의 `session` 객체와 이름이 겹친다. 그래서 `session_page`다.
404는 `error.html`을 `code=404, message=...`로 렌더링한다.

### ② 인증은 Flask 세션 쿠키
- 로그인 성공 시 `session["user_id"] = ...`. `remember=true`면 `session.permanent = True` (14일).
- **`/api/*` 미로그인** → `401 {"ok": false, "error": "unauthorized", "msg": "로그인이 필요합니다"}` (JSON, 리다이렉트 금지)
- **페이지 미로그인** → `302 /login?next=<원래 경로>`
- 가입 성공 시 **바로 로그인 처리** 후 `{"ok": true, "redirect": "/welcome"}`.
- 로그인 응답의 `redirect`: `onboarded`면 `/dashboard`, 아니면 `/welcome`.

### ③ 에러 형식 통일
모든 4xx/5xx JSON은 `{"ok": false, "error": "<코드>", "msg": "<한국어 문장>"}`. 프론트가 `msg`를 그대로 토스트로 띄운다. **`msg`는 사용자에게 보여줄 문장으로 쓴다.** Flask 기본 HTML 에러 페이지가 `/api/*`에서 나가면 안 된다. `errorhandler(404)`, `errorhandler(500)`에서 경로를 보고 분기한다.

### ④ 숫자 · 시간 · null 규칙
- 퍼센트는 **0~100**, 소수 첫째 자리 반올림 (`round(x, 1)`). 0~1 비율로 주면 화면에 0.2%로 나온다.
- 일반 시각은 **KST ISO 문자열** `"2026-10-28T20:15:03"` (마이크로초 제거, 타임존 표기 없이).
- EEG `timestamp`는 **Unix epoch 초(float)**.
- **데이터가 없으면 `null`**. `0`을 주면 "평균 집중 0%"처럼 틀린 값이 그려진다. (예: 채점 세션이 없는 `avg_wrong_rate`, EEG 없는 세션의 `avg_attention`)
- 빈 목록은 `[]`, 없는 객체는 `null`. 키를 빼먹지 않는다.

### ⑤ 오답률 계산 위치
오답률은 **DB에 저장하지 않고 응답할 때 계산**한다.
`wrong_rate = (total - correct) / total * 100`. 여러 세션의 평균은 **문항 수 가중**: `Σ오답 / Σ문항 * 100`. 세션별 오답률의 단순 평균은 틀린 값이다.

### ⑥ 진행 중인 세션은 사용자당 1개
- `ended_at IS NULL`인 세션이 있으면 `/api/session/start`는 `409 already_active` (+ `session_id`)를 준다.
- 프론트는 새로고침하면 `/api/session/active`로 복구한다. 서버 재시작 후에도 DB 기준으로 복구돼야 한다. 메모리 dict에만 두지 않는다.
- `/api/session/<id>`는 **진행 중인 세션도 조회 가능**해야 한다(새로고침 후 통계 복구용).

### ⑦ EEG는 사용자별로 분리
데모 코드는 `eeg_state`가 전역 변수 1개라 두 명이 동시에 쓰면 데이터가 섞였다.
- Socket.IO `connect` 시 세션 쿠키로 user_id를 확인하고 `join_room(f"user:{uid}")`.
- `eeg_data`는 **`to=f"user:{uid}"`로만 emit**. 전체 broadcast 금지.
- 로컬 실행(TGC 1대 = 사용자 1명)은 "현재 진행 중인 세션의 사용자" room으로 보내면 된다. 세션이 없으면 로그인한 모든 사용자에게 보내도 된다(장비 상태 표시용).

---

## 4. EEG 파이프라인 (`eeg/`)

```
TGC(13854) ─JSON─▶ reader ─▶ pipeline.process(frame)
                                ├─ rule 분류
                                ├─ (모델 있으면) ml 예측 — 10초 윈도우
                                ├─ 5초 안정화 → stableState
                                ├─ stableState 바뀔 때만 코칭 메시지 교체
                                ├─ 활성 세션 있으면 1Hz로 eeg_samples INSERT
                                └─ socketio.emit("eeg_data", EegFrame, to=room)
```

**TGC 연결**: `socket.connect((TGC_HOST, 13854))` → `{"enableRawOutput": false, "format": "Json"}` 전송 → `\r`로 구분된 JSON을 줄 단위로 파싱. 끊기면 5초 후 재연결하고, 그동안 `connected: false` 프레임을 emit한다. (데모 `app.py`의 `eeg_reader`를 그대로 써도 된다.)

**rule 분류** (`mock_server.py`의 `rule_state`와 동일하게):
```python
def rule_state(attention, poor):
    if poor >= 50 or attention == 0: return "unknown"
    if poor > 25:  # 신호 약함 → 기준 완화
        return "focus" if attention >= 55 else "relax" if attention >= 30 else "drowsy"
    return "focus" if attention >= 65 else "relax" if attention >= 40 else "drowsy"
```

**안정화**: 같은 후보 상태가 **5프레임 연속**이면 `stableState`를 바꾼다. 코칭 메시지는 `stableState`가 바뀔 때만 새로 고른다(매초 바뀌면 깜빡거림).

**저장**: 활성 세션이 있을 때만, 1초에 1행. `poor_signal`은 그대로 저장하고, **분석할 때 `poor_signal < 50`만 유효 샘플로 쓴다.**

**EegFrame 필드**는 계약서 §3 그대로. 특히 `ruleState`(데모의 `cognitiveState` 아님), `stableState`, `sessionId`, `ts`가 있어야 한다.

**헤드셋 전원 꺼짐**: TGC 는 헤드셋을 못 찾으면 `{"status":"scanning"|"notfound"}` 만 보낸다. 파이프라인은 이것도 `poorSignal 200`(미착용)으로 처리해 화면이 마지막 값에 멈춰 있지 않게 한다. `{"blinkStrength":n}` 같은 비주기 패킷은 무시한다.

**클라우드 배포 시 (구현됨, 계약서 §12)**: 파이프라인은 **채널** 단위로 돈다 — 로컬 채널 1개(TGC/시뮬레이터) + 사용자별 브리지 채널. 학생 PC의 `eeg/bridge_client.py`가 TGC를 읽어 Socket.IO `eeg_push`로 서버에 보내고, 서버는 기기 토큰(`/api/device/token`, sha256 해시 저장)으로 사용자를 식별해 **그 사용자 채널**에서 분류·저장·emit 한다. 브리지 사용자는 로컬 장비 프레임을 받지 않는다. 서버에 헤드셋이 없으면 `.env` 에 `EEG_SOURCE=none`. 가짜 TGC(`backend_handoff/tools/fake_tgc.py`)로 헤드셋 없이 전체 경로를 시험할 수 있다.

**잊힌 세션**: 브라우저를 닫고 종료하지 않은 세션은 `SESSION_MAX_HOURS`(기본 6시간)가 지나면 자동 종료된다 (`services.close_stale_sessions`, 종료 시각 = 마지막 샘플 시각, 자가평가 null, 메모에 `[자동 종료]`).

---

## 5. 개인화 ML (`ml/`) — v2 설계

데모와 v1(2026-10-29)의 문제와 해결이다. **화면에는 `cv_accuracy`(세션 단위 교차검증 정확도)와 실시간 적용 여부(`in_use`)가 표시**된다.

| 문제 (데모 → v1) | v2 에서 바꾼 것 |
|---|---|
| v1: 세션 처음 60초를 기준선으로 빼서 정규화 → 세션을 한 상태로 시작하면 그 뒤가 전부 어긋남, 처음 60초는 모델을 못 씀 | **인과적 맥락 피처**로 교체 — 직전 60초 대비 변화, 세션 누적 평균 대비 변화. 첫 윈도우(10초)부터 바로 계산되고 어긋날 기준선이 없다 |
| v1: `session_progress`가 중요도 1위 — 모델이 뇌파가 아니라 "몇 번째 세션인지"를 외움 (데모 기록 cv 28%, 우연 33%) | 경과 시간·신호 품질은 **모델 입력에서 제외** (계산만 해서 디버깅용으로 남김) |
| v1: 학습 때 진행도(0~1), 예측 때 경과/목표길이 — 정의가 달랐음 | 학습·실시간이 **같은 `WindowStream`** 을 쓴다 (`tests/test_features.py` 가 두 경로의 피처가 같은지 검사) |
| 세션 라벨(자가평가) 하나를 모든 10초 윈도우에 붙임 → 세션 안에서 상태가 바뀐 구간은 라벨 잡음 | **소프트 라벨**: 윈도우의 기본 규칙 분류가 세션 라벨과 같으면 가중치 1.0, 이웃 상태 0.5, 정반대 0.2 (+ 성적 불일치 가중치) |
| 윈도우 단위 정확도는 라벨 잡음 때문에 상한이 낮고, 발표에서 설명하기 어려움 | **세션 단위 평가**: 빠진 세션의 윈도우 확률을 평균 → argmax 가 자가평가와 맞으면 정답. 다수 클래스 기준선도 같이 저장 |
| 정확도가 낮아도 모델을 실시간에 씀 | **게이트**: `cv_accuracy ≥ ML_MIN_ACCURACY(50)` 이고 기준선보다 높고 피처 버전이 같을 때만 `mlState` 사용. 아니면 기본 규칙 |
| 매 윈도우 argmax → 상태가 깜빡임 | 확률 **지수이동평균**(α 0.35) 후 1·2위 차이가 0.08 미만이면 판단 보류(규칙 사용), 그 뒤 5초 안정화 |

### 5-1. 피처 (`ml/features.py`, FEATURE_VERSION 2)
10초 윈도우, 유효 샘플(`poor_signal < 50`, `attention > 0`) 7개 이상. 학습은 5초 간격 슬라이딩, 실시간은 매초.

| 그룹 | feature | 화면 표시 |
|---|---|---|
| 현재 윈도우 | `attention_mean` `attention_std` `attention_slope` `meditation_mean` `meditation_std` | 집중지수 평균·변동·추세, 안정지수 평균·변동 |
| 밴드 비율 (log·상대파워 — 절대값은 착용마다 달라서 안 씀) | `theta_beta_ratio` `engagement`(β/(α+θ)) `alpha_theta_ratio` `alpha_rel` `beta_rel` `high_beta_rel` `theta_rel` `delta_rel` `gamma_rel` | θ/β 비율, 참여지수, … 상대파워 |
| 최근 1분 맥락 | `attention_ctx_delta` `tbr_ctx_delta` `engagement_ctx_delta` | 집중지수 변화(1분) … |
| 세션 누적 맥락 | `attention_run_delta` `tbr_run_delta` | 집중지수 변화(세션) … |
| (입력 아님) | `elapsed_min` `poor_mean` `valid_ratio` | 리포트·디버깅용 |

### 5-2. 라벨과 가중치 (`ml/train.py`)
- 라벨: `good→focus`, `soso→relax`, `bad→drowsy` (세션의 모든 윈도우에 같은 라벨)
- 가중치 = 성적 가중치 × 규칙 일치 가중치
  - 성적(도움말에 안내된 정책): `good`인데 오답률 ≥ 40% → 0.5, `bad`인데 ≤ 15% → 0.6, 그 외 1.0
  - 규칙 일치: 윈도우 안 `rule_label` 최빈값이 세션 라벨과 같음 1.0 · 이웃(집중↔이완, 이완↔졸음) 0.5 · 정반대(집중↔졸음) 0.2
- 클래스 불균형: `class_weight="balanced"`

### 5-3. 학습 조건 · 시점 · 평가
- 조건: 자가평가 세션 ≥ **6개**, 서로 다른 평가 ≥ **2종류**. 미충족이면 `progress.message`로 이유를 알려준다.
- 시점: `/api/session/end` 응답을 먼저 보내고 **백그라운드 스레드**에서 학습한다. 끝나면 `model_updated` 를 그 사용자 room에 emit.
- 모델: `LGBMClassifier(n_estimators=200, learning_rate=0.05, num_leaves=15, min_child_samples=20, subsample=0.8, colsample_bytree=0.8, reg_lambda=1.0, class_weight="balanced")`
- 평가: `GroupKFold`, group = session_id — 세션 10개 이하면 세션 수만큼(LOSO), 그 이상은 5폴드. (6세션을 5폴드로 나누면 소수 클래스 세션 둘이 한 폴드에 묶여 폴드가 버려지고 지표가 100%/100%로 퇴화할 수 있어서.) 빠진 세션의 윈도우 예측 확률 평균 → argmax = 세션 예측.
  `cv_accuracy` = 세션 예측이 자가평가와 일치한 비율(%). `window_accuracy`(참고), `baseline_accuracy`(다수 클래스 비율), 혼동행렬을 `user_models.metrics`(JSON)에 저장.
- `importance`: `feature_importances_`(gain)를 합 1.0으로 정규화, 내림차순.
- 새 모델 저장 시 이전 모델 `is_active=false`. 파일은 `models/user_{uid}_{model_id}.pkl` (모델 + 피처 목록 + 버전 + metrics).
- 데모 기록(시뮬레이터 20세션) 기준: v1 28.3% → v2 **60% (기준선 50%, 윈도우 52%)**. 시뮬레이터는 세션 안에서 상태를 무작위로 바꾸므로 실제 사람보다 어려운 조건이다.

### 5-4. 결과 반영 (`ml/predict.py`, `eeg/pipeline.py`)
- 실시간: 기록 중인 세션의 `WindowStream` 에 매초 샘플을 넣고 → 확률 → EMA → 확신 있을 때 `mlState`, 그 초의 샘플 `ml_label`에 저장. 서버를 재시작해도 그 세션의 저장된 샘플로 맥락을 복구한다.
- 리포트·통계의 상태는 **`ml_label`이 있으면 그것, 없으면 `rule_label`** (`state`, `label_source`).
- 발표용 숫자: `python -m ml.evaluate --user 아이디` (DB 저장 없이 교차검증 결과·혼동행렬·피처 중요도 출력).

---

## 6. 집계 규칙 (응답 만들 때)

| 항목 | 규칙 |
|---|---|
| 유효 샘플 | `poor_signal < 50 AND attention > 0` |
| `avg_attention` | 유효 샘플 평균. 여러 세션이면 **샘플 수 가중** |
| `focus/relax/drowsy_ratio` | 유효 샘플 중 상태 비율(0~100) |
| `dominant_state` | 가장 많은 상태, 유효 샘플 없으면 `"unknown"` |
| `duration_seconds` | `ended_at − started_at` (진행 중이면 현재까지) |
| `streak_days` | 오늘(없으면 어제)부터 거꾸로 학습한 날이 끊길 때까지 |
| `samples?max=` | 초과하면 균등 구간으로 나눠 구간 평균 attention과 최빈 상태로 다운샘플 |
| `correlation` | 채점 세션 3개 이상일 때 (평균 집중, 오답률) 피어슨 r과 회귀선 |
| 추천 | 미해결 오답 자료 → 상태별 난이도(`easy:[1]`, `mid:[2,3]`, `hard:[3,4]`, 최근 5세션 자료는 뒤로) → 복습 |

세부 문구(코칭 헤드라인, 팁, 플랜)는 `mock_server.py`의 `api_coaching`, `api_recommend` 로직을 그대로 옮겨도 된다.

---

## 7. 성능 · 안정성 체크

- `eeg_samples`는 사용자 1명 · 하루 1시간이면 3,600행이 생긴다. 집계는 SQL `GROUP BY`/인덱스(`session_id, ts`)로 하고, 파이썬으로 전부 불러오지 않는다.
- 종료된 세션의 EEG 요약(`eeg` 블록)은 바뀌지 않으므로 캐시하거나 세션 종료 시 계산해서 저장해도 된다(컬럼 추가는 자유).
- DB 세션은 요청마다 열고 닫는다(`scoped_session` + `teardown_appcontext`에서 `remove()`). EEG 스레드는 자기 세션을 따로 쓴다.
- `SECRET_KEY`, DB 비밀번호는 환경변수. **절대 git에 올리지 않는다.**
- 다른 사용자 리소스(세션·오답노트) 접근은 **404**로 응답한다(존재 여부 노출 금지).
- 로그인은 아이디당 5분에 8번 실패하면 429 (`LOGIN_MAX_FAILS`, IP 기준은 4배 — 교실 공유 IP 보호). 메모리에만 둔다. 리버스 프록시(nginx·ALB) 뒤에서는 `TRUST_PROXY=1` 을 켜야 실제 클라이언트 IP 를 본다(안 켜면 모든 요청이 프록시 IP 하나로 묶여 전체가 잠길 수 있다).
- 응답 헤더: `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`(PDF iframe 은 같은 출처라 허용), `/api/*` 는 `Cache-Control: no-store`. HTTPS 뒤에서는 `COOKIE_SECURE=1`.
- 스키마가 바뀌면 `db.SCHEMA_PATCHES` 에 ALTER 를 추가한다. 서버가 켜질 때 빠진 컬럼만 자동으로 추가하므로(`db.ensure_schema`) 팀원이 ALTER 를 직접 돌릴 필요가 없다.

---

## 8. 구현 순서 (마일스톤)

| 단계 | 할 일 | 끝났는지 확인 |
|---|---|---|
| 1 | DB(`schema.sql`), 설정, 인증(로그인·가입·로그아웃·`/api/me`), 모든 페이지 라우트 | `contract_test.py --only auth,pages` 통과 |
| 2 | 자료 등록(`seed_materials.sql`), `/api/materials*`, 파일 서빙 | `--only materials` |
| 3 | 세션 시작/종료/취소/복구, 성적, 세션 목록·상세·샘플 (EEG 없이) | `--only sessions` |
| 4 | 오답노트, 성적 분석, 집중 분석, 대시보드, 코칭, 내보내기, 탈퇴 | `--only wrongnote,analytics,account` |
| 5 | EEG 리더 + 파이프라인 + 소켓 room | `--only socket` + 헤드셋으로 실제 세션 1회 |
| 6 | ML 학습/예측, `/api/model*`, `model_updated` | 자가평가 세션 6개 후 모델 생성 확인 |
| 7 | 전체 | `contract_test.py` 전부 통과 → 연동 완료 |

각 단계마다 **목 서버와 같은 화면 흐름**을 브라우저로 한 번 눌러본다: 가입 → 시작 가이드 → 자료 → 세션 → 종료(성적 입력) → 리포트 → 오답 추가 → 기록 → 성적 분석.

---

## 9. 검사 스크립트 사용법

```bash
pip install -r requirements-dev.txt
python -m pytest -q                                          # 단위 테스트 29개 (DB·서버 없이: 피처, 소프트 라벨, 교차검증, 게이트, 리더, 파이프라인, 집계)
python backend_handoff/contract_test.py                      # http://localhost:5000 전체 검사 (171개)
python backend_handoff/contract_test.py --base http://localhost:5000 --only sessions,wrongnote
python backend_handoff/contract_test.py --verbose            # 통과 항목도 출력
python backend_handoff/tools/fake_tgc.py                     # 가짜 ThinkGear Connector (헤드셋 모드 경로 시험, 다른 창에서 run_backend.bat)
```
Windows 에서는 `run_tests.bat` 하나로 단위 테스트 + 계약 테스트를 돌린다.
- 매번 **새 테스트 계정을 만들어 검사하고 마지막에 탈퇴**한다. 실제 데이터는 건드리지 않는다.
- 학습 자료가 1개 이상 등록돼 있어야 한다(`seed_materials.sql` 먼저 실행 — `DB_SETUP.md` 참고).
- 실패하면 어떤 엔드포인트의 어떤 필드가 계약과 다른지 출력된다. 예:
  `✗ GET /api/sessions → items[0].eeg.avg_attention: number|null 이어야 하는데 str`
- 참고 구현 확인: `python mock_server.py --reset` 후 같은 스크립트를 돌리면 전부 통과한다.

---

## 10. 질문이 생기면

1. `API_CONTRACT.md`에 있는지 찾는다.
2. 없거나 애매하면 `mock_server.py`에서 해당 라우트를 보고 같은 결과를 낸다.
3. 그래도 프론트가 기대하는 게 불분명하면 `static/js/pages/<페이지>.js`에서 그 필드를 어떻게 쓰는지 본다.
4. 계약을 바꿔야 하면 **혼자 바꾸지 말고** 프론트 담당과 합의한 뒤 `API_CONTRACT.md`를 먼저 고친다.
