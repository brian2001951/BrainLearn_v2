# BrainLearn

MindWave2 EEG 기반 학습 코칭 플랫폼 — Flask + MySQL 8 + LightGBM + Socket.IO.
프론트엔드는 **API 계약서 + 목(mock) 서버** 방식으로 먼저 만들었고, 실제 백엔드(`app.py`)가 같은 계약을 구현한다.

- `API_CONTRACT.md` — 모든 엔드포인트·응답 형식 (프론트·백엔드 공통 기준)
- `app.py` + `api/` `eeg/` `ml/` — 실제 백엔드 (MySQL · ThinkGear 헤드셋 · 개인화 모델 · EEG 브리지)
- `mock_server.py` — 계약서를 그대로 구현한 개발용 서버 (MySQL·헤드셋 불필요)
- `HANDOFF.md` — 진행 상황·남은 일 (이어받는 사람이 가장 먼저 읽는 파일)

## 1. 바로 실행해보기

### 실제 백엔드 (MySQL + 헤드셋 + 개인화 모델)

처음 한 번: `backend_handoff/DB_SETUP.md` 대로 MySQL에 `schema.sql` → `seed_materials.sql` 실행.

| 실행 파일 | 용도 |
|---|---|
| `run_backend.bat` | 실제 헤드셋(ThinkGear Connector)으로 실행. 처음 실행하면 `.env`를 만들어 메모장으로 열어줘요 → DB 비밀번호·SECRET_KEY 입력 후 다시 실행 |
| `run_backend_sim.bat` | 헤드셋 없이 가짜 뇌파로 실행 (발표 리허설·개발용). 기록은 실제 MySQL에 저장돼요 |

```bash
pip install -r requirements-backend.txt
python app.py                 # .env 의 EEG_SOURCE (기본 tgc = 실제 헤드셋)
python app.py --simulator     # 헤드셋 없이
```

- 시뮬레이터 모드에서는 **설정 → 개발자 도구**에서 뇌파 상태 바꾸기, **데모 기록 넣기**(기록 없는 계정만, 개인화 모델까지 실제로 학습)가 돼요. 전체 초기화는 실제 DB라서 없어요 (목 서버에서만).
- 개인화 모델 파일은 `models/`에 저장돼요 (GitHub 제외).
- 서버를 **다른 PC나 클라우드**에 두고 헤드셋은 내 PC에 있을 때: 서버 `.env` 에 `EEG_SOURCE=none`, 설정 → "다른 컴퓨터에서 헤드셋 연결"에서 토큰을 발급한 뒤 내 PC에서 `run_bridge.bat 서버주소 토큰` (상세: `API_CONTRACT.md` §12).
- 헤드셋 없이 헤드셋 모드 경로를 시험하려면 `python backend_handoff/tools/fake_tgc.py` 를 켜고 `run_backend.bat` 을 실행해요.

### 목 서버 (DB·헤드셋 없이 프론트만)

**Windows**: `run_mock.bat` 더블클릭 → 브라우저가 자동으로 열려요.

**직접 실행**
```bash
pip install -r requirements.txt
python mock_server.py             # http://localhost:5000, 빈 상태로 시작
python mock_server.py --demo      # demo / demo1234 계정 + 3주치 시연 기록
python mock_server.py --reset     # 저장된 데이터 지우고 처음부터
```

- 처음엔 **빈 상태**예요. 랜딩 → 회원가입 → 시작 가이드 → 대시보드 순서로 실제 사용자처럼 시작하면 돼요.
- 데이터는 `mock_data.pkl`에 저장돼서 서버를 껐다 켜도 남아요.
- 시연용 기록이 필요하면 **설정 → 개발자 도구 → 데모 기록 넣기** (기록 없는 계정에서만), 다 지우려면 **전체 초기화**.
- EEG는 시뮬레이터가 1초마다 만들어요. 설정 → 개발자 도구에서 집중/이완/졸음/신호 불량/연결 끊김으로 바꿀 수 있어요.
- 학습 자료 PDF는 `static/materials/서원고/2학년/영어/3.Lets_Live_in_Harmony/` 아래에 넣으면 자동으로 목록에 떠요. 이미 등록된 자료의 번호는 바뀌지 않아요.

## 사용자 흐름

```
랜딩(/) ─ 가입(/register) ─ 시작 가이드(/welcome) ─ 대시보드(/dashboard: 오늘 목표 · 시작 체크리스트)
                                                        │
          학습 자료(/materials) ─ 학습 세션(/session) ─ 세션 종료: 자가평가 + 맞은 개수 → 오답률
                                                        │
                       세션 리포트(/report) ─ 오답노트(/wrongnote) · 학습 기록(/history)
                                                        │
                  성적 분석(/grade) · 집중 분석(/analysis) · AI 코칭(/coaching) · 설정(/settings) · 도움말(/help)
```

## 2. 폴더 구조

```
brainlearn/
├── API_CONTRACT.md          # 프론트 ↔ 백엔드 계약서
├── mock_server.py           # 목 서버 (계약서 구현 + EEG 시뮬레이터 + 데모 데이터)
├── requirements.txt
├── templates/
│   ├── base.html            # 앱 레이아웃 (상단바 · 사이드바 · 스크립트)
│   ├── base_public.html     # 공개 페이지 레이아웃 (랜딩 · 로그인 · 회원가입)
│   ├── _icons.html          # SVG 아이콘 스프라이트
│   ├── _auth_visual.html    # 로그인/회원가입 왼쪽 패널
│   ├── _score_modal.html    # 성적 입력/수정 모달 (리포트 · 성적분석 공용)
│   ├── index.html  login.html  register.html  error.html
│   └── dashboard.html  session.html  report.html  grade.html
│       wrongnote.html  analysis.html  coaching.html  settings.html
└── static/
    ├── css/app.css          # 디자인 시스템 (토큰 · 컴포넌트 · 반응형)
    ├── js/core.js           # BL: API 래퍼, 토스트, 모달, 포맷터, EEG 소켓 허브
    ├── js/charts.js         # BLChart: 의존성 없는 SVG 차트 (line/bars/donut/scatter/sparkline/strip)
    ├── js/widgets.js        # BLW: 페이지 공용 위젯 (모델 카드, 세션 목록, 추천, 성적 모달)
    ├── js/pages/*.js        # 페이지별 스크립트
    ├── js/vendor/socket.io.min.js   # 오프라인 시연 대비 로컬 번들
    └── img/                 # 로고, 파비콘, 우왕 마스코트, 랜딩 이미지
```

## 3. 페이지

| 경로 | 화면 | 핵심 기능 |
|---|---|---|
| `/` | 랜딩 | 서비스 소개, 가입 유도 |
| `/login` `/register` | 인증 | 아이디 중복 실시간 확인, 비밀번호 강도, 로그인 유지, `?next=` 복귀, 가입 즉시 로그인 |
| `/welcome` | 시작 가이드 | 이름·학교·학년, 하루 목표·세션 길이, 헤드셋 연결 확인 |
| `/materials` | 학습 자료 | 유형별 자료 + 내 학습 횟수·최근 오답률·남은 오답, 필터·정렬·검색 |
| `/history` | 학습 기록 | 전체 세션 날짜별 목록, 기간·유형·성적·자가평가 필터, 성적 바로 입력, CSV 내보내기 |
| `/help` | 도움말 | 사용 흐름, 상태 의미, 오답률 계산, 모델, 장비 문제, FAQ, 데이터 안내 |
| `/dashboard` | 대시보드 | 시작 체크리스트(신규), KPI(집중도·오답률·오늘 목표·연속일), 오늘 집중 흐름, 실시간 EEG, 추천 자료, 최근 세션, 모델 상태, 복습할 오답 |
| `/session` | 학습 세션 | 자료 검색·필터, PDF 뷰어, 실시간 상태·코칭, 졸음 경고, 새로고침 시 세션 복구, **종료 모달: 자가평가 3단계 + 맞은 개수/전체 문항 → 오답률 자동 계산**, 기록 없이 종료 |
| `/report` | 세션 리포트 | 타임라인(상태 배경), 상태 분포, 구간별 집중, 평균 비교, 인사이트, 다음 전략, 성적 수정, 틀린 문항 오답노트 일괄 등록(`3, 7, 12-14`) |
| `/grade` | 성적 분석 | 오답률 추이, 카테고리별·자가평가별·뇌파 상태별 오답률, 집중도-오답률 상관(r), 미입력 세션 알림, 채점 기록 수정 |
| `/wrongnote` | 오답노트 | 상태별 원인 진단, 해결/되돌리기, 메모 인라인 수정, 필터·검색 |
| `/analysis` | 집중 분석 | 7/30/90일, 일별 추이(집중/시간/오답률), 시간대별 골든타임, 상태 분포, 카테고리별 집중, 패턴 인사이트 |
| `/coaching` | AI 코칭 | 상황별 메시지, 오늘의 플랜, 실시간 코칭, 맞춤 팁, 추천 자료 |
| `/settings` | 설정 | 프로필·목표, 비밀번호 변경, EEG 신호 진단, EEG 브리지 토큰, 모델 상태(검증 정확도·기준선·실시간 적용 여부)·재학습, CSV 내보내기, 회원 탈퇴, 개발자 도구(시뮬레이터 모드) |

## 4. 실제 백엔드 (`app.py`)

`backend_handoff/BACKEND_GUIDE.md` 설계대로 구현했고, `contract_test.py` 171개 항목을 전부 통과한다
(MySQL 8.0 기본 sql_mode · 헤드셋 모드 · 시뮬레이터 모드 · 브리지 모드).

```
app.py              # 앱 생성 · 페이지 라우트 · 보안 헤더 · 에러 처리 · Socket.IO(브라우저 + 브리지) · 잊힌 세션 정리 · 실행
config.py           # .env / 환경변수 (DB_URL, SECRET_KEY, EEG_SOURCE, ML_MIN_ACCURACY, SESSION_MAX_HOURS, LOGIN_*, COOKIE_SECURE)
db.py               # MySQL 접근 (SQLAlchemy Core + PyMySQL) · 빠진 컬럼 자동 추가(ensure_schema)
services.py         # 공용 계산: 세션 EEG 요약(SQL GROUP BY + 캐시), 오답률, 직렬화, 잊힌 세션 자동 종료
auth.py             # 로그인(시도 제한) · 가입 · /api/me · 비밀번호 · 탈퇴 (bcrypt/scrypt 해시 모두 지원)
api/                # materials · sessions · wrongnote · analytics(성적·분석·대시보드·코칭·CSV) · model(모델·시스템·개발자 도구) · device(브리지 토큰)
eeg/reader.py       # ThinkGear Connector TCP 13854 리더 (5초 재연결, \r·\r\n 구분, 헤드셋 꺼짐 status 처리)
eeg/pipeline.py     # 채널(로컬 1 + 사용자별 브리지) · rule 분류 · ML 예측 · 5초 안정화 · 코칭 · 1Hz 저장 · room 별 emit
eeg/simulator.py    # 헤드셋 없을 때 TGC 형식 패킷 생성 (같은 파이프라인을 탄다)
eeg/bridge_client.py# 학생 PC에서 실행: TGC → 서버 eeg_push (클라우드 배포용)
ml/features.py      # 10초 윈도우 + 1분·세션 맥락 피처 (WindowStream, 학습·실시간 공용)
ml/train.py         # 소프트 라벨 · 세션 단위 GroupKFold 교차검증 · LightGBM 학습 · 모델 상태
ml/predict.py       # 모델 로드 · 적용 게이트(정확도 ≥ 기준, 기준선 초과, 피처 버전) · 확률 스무딩
ml/evaluate.py      # 발표용 오프라인 평가: python -m ml.evaluate --user 아이디
tests/              # 단위 테스트 29개 (DB 없이): python -m pytest -q
```

검사 (Windows 는 `run_tests.bat`):
```bash
pip install -r requirements-dev.txt
python -m pytest -q                                            # 단위 테스트 (DB·서버 불필요)
python backend_handoff/contract_test.py --base http://localhost:5000   # 계약 테스트 (서버 실행 중)
```

## 5. 브라우저 지원

최신 Chrome / Edge / Safari / Firefox. PDF는 브라우저 내장 뷰어로 표시된다 (확대·축소는 Chrome/Edge에서 가장 잘 동작).

## 뇌파 분류 검증 (블록 측정)

자가평가(세션당 라벨 1개) 대신, 과제로 상태를 유도해 구간마다 라벨을 붙이는 블록 설계로 분류 성능을 검증한다.

1. ThinkGear Connector 를 켜고 헤드셋 착용 → `run_calibrate.bat` (이름 = 웹 로그인 아이디, 약 18분)
   - 눈 감고 휴식 / 암산(1000에서 7씩 빼기) / 눈 뜨고 + 응시 를 6라운드 반복 (라운드마다 순서 섞음)
2. `run_block_eval.bat` → `calibration_results/` 에 그림(PNG)·결과(JSON)
   - 라운드 단위 교차검증(Leave-One-Round-Out) + 라운드 내 제한 순열검정(p값)
   - 비교: 현재 규칙(고정 임계값) vs 집중지수만 vs 전체 피처 LightGBM
   - 신호 점검: 눈 감은 블록의 α 상대파워가 눈 뜬 블록보다 큰지 (Berger 효과)
   - 여러 명이면 사람 간(교차 피험자) 평가도 출력
3. `--save-thresholds` 로 저장된 `models/rule_thresholds/<아이디>.json` 은 실시간 기본 규칙의 개인 임계값으로
   서버 재시작 없이 반영된다 (없으면 고정값 65/40).
