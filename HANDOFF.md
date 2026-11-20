# BrainLearn 인수인계 요약

> 다른 AI나 팀원이 이 프로젝트를 이어받을 때 가장 먼저 읽을 파일이에요.
> 실행 방법은 `README.md`, 백엔드 구현 기준은 `backend_handoff/BACKEND_GUIDE.md`를 봐요.
> 저장소: https://github.com/brian2001951/brainlearn_v2

## 1. 프로젝트 한 줄 요약
MindWave2 뇌파 장비로 학습 상태(집중 · 이완 · 졸음)를 측정하고, 자가평가와 맞은 개수 입력을 모아
계정별 개인화 AI 모델을 학습시키는 EEG 학습 코칭 플랫폼. 충북대 정보통신공학부 졸업작품.

## 2. 확정된 결정
- 스택: Flask + MySQL 8 + LightGBM + Socket.IO (변경하지 않음)
- 성적 입력: 사용자가 **맞은 개수**와 **전체 문항 수**를 입력하면, 오답률은 자동 계산해서 기록
  - 오답률 = (전체 − 맞은 개수) ÷ 전체 × 100
  - 오답률은 DB에 저장하지 않고 응답할 때 계산
- 평균 오답률은 단순 평균이 아니라 **문항 수 가중 평균**
- 세션 상태는 `focus` · `relax` · `drowsy` 3가지 + 신호 불량 시 `unknown`
- 사용자당 진행 중인 세션은 1개만 허용
- 뇌파 데이터는 사용자별로 분리 (Socket.IO 사용자별 room `user:<id>`, 목 서버도 이 구조로 동작)
- 개인화 모델은 사용자마다 따로 학습하고 저장
- 데모 단계라서 기존 구조를 바꾸는 것은 자유로움

## 3. 완료된 것
- 프론트엔드 전체: 랜딩, 가입/로그인, 시작 가이드, 대시보드, 학습 자료, 학습 세션, 세션 리포트, 성적 분석, 오답노트, 집중 분석, AI 코칭, 학습 기록, 설정, 도움말
- 목 서버(`mock_server.py`)가 계약서를 그대로 구현
- `backend_handoff/contract_test.py`: 171개 항목 전부 통과 (목 서버·실제 백엔드)
- `backend_handoff/schema.sql`: MariaDB에서 문법 검증 완료
- 팀원용 `BACKEND_GUIDE.md` 작성 완료
- **2026-10-28 프론트 점검** (전 페이지 크롤: 데스크톱·모바일 × 빈 계정·데모 계정 / 학습 흐름 E2E / 코드 리뷰 / 재현 시나리오 15개 통과)
  - 시뮬레이터: 다른 계정의 미종료 세션이 샘플을 가로채던 버그 → 사용자별 상태·room으로 변경
  - 보안: 로그인 `next` 오픈 리다이렉트 차단. XSS는 점검 결과 없음 (모든 사용자 입력 `esc()`/`textContent`)
  - 세션 시작·종료 중복 요청, 자유 학습 취소 시 상태 꼬임, 버튼 라벨 유실
  - 성적 소수 입력 차단(프론트·목 서버), 문항 번호 `12 - 14`·en dash 처리 + 잘못된 번호 저장 차단
  - 계약 변경: `SessionItem.material`에 `question_count` 추가 (성적 모달 '전체 문항' 기본값용), 코칭 아이콘 키에 `flame` 추가
  - 모바일: 세션 페이지 스크롤 불가, 설정 페이지 가로 넘침, 성적분석 KPI 줄바꿈
  - Pretendard 폰트 로컬 번들 → 인터넷 없이 시연 가능 (외부 CDN 의존 0개)
  - `run_mock.bat`: 에러 출력 숨김 제거, 5000번 포트 점유 시 경고, CRLF 고정

- **2026-10-28 DB 정리** (내 PC MySQL `brainlearn`)
  - 예전(v1) 구조였던 DB를 현재 계약(`schema.sql`) 구조로 변환 완료. 사용자 3 · 자료 22 · 세션 18 · 뇌파 샘플 1,433개 전부 옮김
  - 예전 테이블은 `brainlearn_old` DB에 그대로 보관, 변환 전 전체 백업은 `db_backup_20261028.sql` (GitHub 제외)
  - 끝나지 않은 채 남아 있던 세션 3개는 종료 처리, 깨져 있던 뇌파 시각은 1초 간격으로 복원
  - 예전 개인화 모델(`user_models`)은 형식이 달라 옮기지 않음 → 새 백엔드에서 다시 학습
  - 팀원용: `backend_handoff/DB_SETUP.md` (MySQL 설치 → `schema.sql` → `seed_materials.sql` → `.env`)

- **2026-10-29 실제 백엔드 구현** (`app.py` + `auth.py` `api/` `eeg/` `ml/` — 구조는 BACKEND_GUIDE.md 그대로)
  - `contract_test.py` 158/158 통과: 헤드셋(TGC) 모드 · 시뮬레이터 모드 둘 다, MySQL 8 기본 sql_mode(ONLY_FULL_GROUP_BY · STRICT)에서
  - 실제 EEG 경로 검증: 가짜 ThinkGear Connector(TCP, `\r` 구분 JSON, 쪼개진 패킷, blink 패킷, 연결 끊김→재연결)로 저장·소켓 전송 확인
  - 개인화 모델: 데모 기록 20세션으로 실제 LightGBM 학습 → `cv_accuracy`(세션 단위 GroupKFold) 저장, 60초 기준선 이후 실시간 `mlState` · `ml_label` 저장 확인
  - 사용자 분리: 세션 없는 다른 사용자에게는 `sessionId: null`, ML·기록은 가장 최근 시작한 세션 1개에만
  - 예전 계정 비밀번호: bcrypt · werkzeug scrypt/pbkdf2 · `!`(로그인 불가) 모두 처리
  - 브라우저 점검: 데모 계정으로 전 페이지 + 세션 시작, 콘솔 오류 0
  - 실행: `run_backend.bat`(헤드셋) / `run_backend_sim.bat`(헤드셋 없이). 설정은 `.env`(`.env.example` 참고)
  - 참고: 같은 시각 다른 세션이 만든 백엔드 일부가 남아 있음 — `core.py`, `api/system.py`, `run_server.bat`, `run_server_demo.bat`는 지금 코드에서 쓰지 않음 (지워도 됨)

- **2026-11-09 백엔드·프론트 점검 및 보강** (샌드박스에 MySQL 8.0.46 설치, 기본 sql_mode ONLY_FULL_GROUP_BY·STRICT)
  - **MySQL 8 검증 완료**: `schema.sql` → `seed_materials.sql` → `app.py --simulator` → `contract_test.py` **171/171 통과** (목 서버도 171/171). 이전 미완료 1번 해결
  - **개인화 모델 v2** (`ml/`): 데모 기록 20세션에서 v1 은 cv 28.3%(우연 33% 미만)이고 `session_progress` 가 중요도 1위 — 뇌파가 아니라 "몇 번째 세션인지"를 외우고 있었음.
    → 인과적 맥락 피처(직전 1분·세션 누적 대비 변화), 시간·신호품질 피처 제외, 소프트 라벨(규칙 일치 1/0.5/0.2 × 성적 가중치), **세션 단위 평가**(빠진 세션의 윈도우 확률 평균 → 자가평가 일치율), 다수 클래스 기준선·윈도우 정확도·혼동행렬 저장(`user_models.metrics`), 실시간 EMA 스무딩 + 적용 게이트(정확도 ≥ 50% 이고 기준선 초과).
    → 같은 데모 기록에서 **60% (기준선 50%, 윈도우 52%)**, 중요도 1위 집중지수 평균. 학습·실시간이 같은 `WindowStream` 을 써서 피처 불일치가 구조적으로 불가능. 60초 기준선 대기도 없어져 첫 10초부터 모델 적용
  - **EEG 브리지 구현** (계약서 §12): `GET/POST/DELETE /api/device/token`, Socket.IO `eeg_push`(토큰 인증), `eeg/bridge_client.py`, `run_bridge.bat`, `EEG_SOURCE=none`. 파이프라인을 채널 구조(로컬 1 + 사용자별 브리지)로 바꿔 사용자 신호가 섞이지 않음. 가짜 TGC → 브리지 → 서버 → 세션 저장까지 확인, 잘못된 토큰 거부·비로그인에 신호 미노출 확인
  - **헤드셋 경로 보강**: TGC `\r\n` 구분 허용, 헤드셋 꺼짐(`status: notfound/scanning`) → 미착용 처리(화면이 마지막 값에 멈추지 않음), `backend_handoff/tools/fake_tgc.py`(쪼개진 패킷·blink·끊김 재현)로 헤드셋 모드 전체 경로 검증
  - **운영 보강**: 로그인 시도 제한(아이디 8회/5분, IP 32회), 보안 헤더(nosniff·SAMEORIGIN·no-store), `COOKIE_SECURE`, 잊힌 세션 자동 종료(`SESSION_MAX_HOURS` 6h, 마지막 샘플 시각으로 종료), `/api/dev/eeg` 로그인 필수, 스키마 자동 보정(`db.ensure_schema` — 예전 DB 로 켜도 `metrics` 컬럼 자동 추가)
  - **프론트**: 모델 카드에 실시간 적용 여부·기준선·윈도우 정확도 표시, 설정에 EEG 브리지 토큰 카드, 학습 기록 KPI 를 전체 기간 서버 통계로(이전엔 최근 100개 기준), 성적·집중·오답노트 필터 응답 순서 경쟁 수정, 실제 백엔드에서 목 서버 전용 "전체 초기화" 숨김, 도움말 모델 설명 갱신. 성적 분석의 자료 없는 세션 표기 `기타` → `자유 학습`
  - **독립 코드 리뷰 반영**: 세션 ≤10개는 LOSO 교차검증(소수 클래스 폴드 누락 방지), 규칙 라벨 동률 고정 해소(학습 재현성), 채널별 tick 락, 브리지 토큰 strip·쿼리스트링 제거, `TRUST_PROXY`(ProxyFix), 브리지 클라이언트가 서버 측 끊김(토큰 무효화) 시 안내 후 종료, 모델 카드 `in_use` 를 실제 파이프라인 판단과 동일 기준으로
  - **검증**: 단위 테스트 29개(`tests/`, DB 불필요), 전 페이지 크롤(데스크톱·모바일 × 빈 계정·데모 계정 × 실제 백엔드·목 서버) 콘솔 오류·실패 요청·가로 넘침 0, 학습 흐름 E2E 15단계 통과(가입 → 세션 → 새로고침 복구 → 종료·성적 → 리포트 → 오답노트 → 기록 → 성적 분석 → 자유 학습 취소)
  - 문서: `API_CONTRACT.md`(§10 ModelStatus 추가 필드, §12 브리지 API), `BACKEND_GUIDE.md`(§5 ML v2, §4·§7·§9), `README.md`, `DB_SETUP.md`, `.env.example`, `requirements-dev.txt`, `requirements-bridge.txt`, `run_tests.bat`

## 4. 아직 안 된 것 (우선순위 순)
1. **PC에서 실제 MindWave2 헤드셋으로 세션 1회**: ThinkGear Connector 실행 → `run_backend.bat` → 서버 창에 `ThinkGear Connector 연결 성공` → 상단 `EEG 연결됨` → 세션 시작·종료 → 리포트. 리더 코드는 가짜 TGC 로 검증했지만 실제 장비로는 새 백엔드에서 아직 안 붙여봄
2. **실제 사람 데이터로 모델 확인**: 자가평가 세션 6개 이상 쌓이면 `python -m ml.evaluate --user 아이디` 로 세션 단위 정확도·혼동행렬을 뽑는다. **발표·책자에는 이 값(= 설정 화면의 검증 정확도)을 쓴다.** 시뮬레이터 데모 기록의 60%는 "시뮬레이터가 세션 안에서 상태를 무작위로 바꾸는" 어려운 조건의 값이라 실제 사람 데이터와 다를 수 있음
3. (선택) 클라우드 배포 실전: `EEG_SOURCE=none` 서버 + HTTPS(`COOKIE_SECURE=1`) + 리버스 프록시 뒤면 `TRUST_PROXY=1` + 학생 PC `run_bridge.bat`. 코드는 준비됐고 실제 서버에서 돌려본 적은 없음
4. 브라우저 호환성: Chromium(Chrome for Testing 153)에서만 자동 점검함 (Edge 는 같은 엔진, Firefox·Safari 미확인)
5. 낮음: 개인화 모델 학습이 세션 종료 때마다 전체 데이터로 다시 돌아감 (20세션 기준 7초, 수백 세션이면 수십 초 — 그래도 백그라운드라 화면은 안 멈춤)

## 5. 실행 방법 (요약)
- 실제 백엔드: `run_backend.bat` (헤드셋) / `run_backend_sim.bat` (헤드셋 없이) — 처음엔 `.env`에 DB 비밀번호 입력. 예전 DB 로 켜도 빠진 컬럼은 자동 추가됨
- 목 서버: `run_mock.bat` 실행 → 브라우저에서 `http://localhost:5000`
- 직접 실행: `pip install -r requirements.txt` → `python mock_server.py --demo`
- 검사: `run_tests.bat` (단위 테스트 + 계약 테스트) 또는 `python -m pytest -q` / `python backend_handoff/contract_test.py --base http://localhost:5000`
- 모델 평가(발표용): `python -m ml.evaluate --user 아이디`
- 헤드셋 없이 헤드셋 모드 시험: `python backend_handoff/tools/fake_tgc.py` + `run_backend.bat`
- 다른 PC 헤드셋 연결: 서버 설정 페이지에서 토큰 발급 → 그 PC에서 `run_bridge.bat 서버주소 토큰`
- 목 서버는 템플릿을 캐시하므로 HTML 수정 후에는 서버를 다시 켜야 반영됨

## 6. 사용자(개발자) 정보
- 충북대학교 정보통신공학부 4학년 재학생, 졸업작품 담당
- 작업 환경: Windows PC (바탕화면 `BrainLearn_v2` 폴더)
- 소통 선호: 간결한 한국어, 검증된 방법을 구조화된 가이드 형태로 받기를 선호

## 7. 주의할 점
- `mock_data.pkl`은 테스트 데이터라 Git에 올리지 않음 (`.gitignore`에 포함)
- 학습 자료 PDF는 `static/materials/서원고/2학년/영어/` 아래에 있으며, 파일명을 바꾸면 자료 ID가 바뀔 수 있음
- 공개 여부: GitHub 저장소는 공개(public)로 유지하기로 결정 (2026-10-29). 팀원은 Collaborator로 초대
