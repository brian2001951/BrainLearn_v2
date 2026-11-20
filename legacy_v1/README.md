# BrainLearn 설치 및 실행

## 1. 폴더 구조

```
프로젝트루트/
├── app.py
├── db.py
├── personalize.py
├── import_materials.py
├── templates/
│   ├── index.html
│   ├── dashboard.html
│   ├── session.html
│   └── report.html
└── static/
    └── materials/
        └── 서원고/
            └── 2학년/
                └── 영어/
                    └── 3.Lets_Live_in_Harmony/
                        ├── [본문학습] *.pdf
                        ├── [최다빈출 공략] *.pdf
                        ├── [최다오답 공략] *.pdf
                        └── [최상위 공략] *.pdf
```

**주의**: HTML 파일은 `templates/` 폴더로 옮겨야 Flask `render_template`이 찾을 수 있다.
PDF/HWP 자료는 `static/materials/...` 아래로.

## 2. MySQL 사전 준비

MySQL 콘솔에서:

```sql
CREATE DATABASE brainlearn DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'brainlearn'@'localhost' IDENTIFIED BY '여기에_비밀번호';
GRANT ALL PRIVILEGES ON brainlearn.* TO 'brainlearn'@'localhost';
FLUSH PRIVILEGES;
```

비밀번호를 다르게 쓰려면 환경변수로 지정:

```bash
# Windows (PowerShell)
$env:DB_URL="mysql+pymysql://brainlearn:내비번@localhost:3306/brainlearn?charset=utf8mb4"

# Linux/Mac
export DB_URL="mysql+pymysql://brainlearn:내비번@localhost:3306/brainlearn?charset=utf8mb4"
```

## 3. Python 패키지 설치

```bash
pip install flask flask-socketio sqlalchemy pymysql cryptography scikit-learn
```

## 4. DB 초기화 + 자료 등록

```bash
# (1) 테이블 생성
python db.py

# (2) 서원고 자료 PDF/HWP 일괄 등록
python import_materials.py
```

`import_materials.py`는 `static/materials/서원고/2학년/영어/<단원>/` 안의
PDF/HWP를 자동으로 탐색해서 카테고리별로 등록한다.
파일명이 `[본문학습] ...`, `[최다빈출 공략] ...` 형태면 자동 분류.

## 5. 서버 실행

```bash
python app.py
```

브라우저에서 `http://localhost:5000` 접속.

## 6. 사용 흐름

1. **랜딩(/)** → 시작 클릭 → 대시보드(/dashboard)
2. **대시보드** → "학습 시작" → 세션(/session)
3. **세션 페이지**:
   - 카테고리 선택 (본문학습/최다빈출/최다오답/최상위)
   - 자료 클릭 → 세션 자동 시작 + PDF 표시 + EEG 1Hz로 DB 저장
   - 우측 패널: 실시간 인지상태 + 코칭 메시지
   - 우측 상단 "세션 종료" → 자가평가 모달 (😊/😐/😴) → 저장
4. **리포트(/report?session_id=N)**:
   - 세션 통계 (학습시간, 평균 집중도, 효율)
   - 집중도 타임라인
   - 상태 분포 도넛 + 파형별 평균
   - **개인화 AI 모델 정보** (정확도, feature importance)

## 7. 개인화 모델 학습 시점

- 세션 종료 시 백그라운드 스레드로 자동 재학습
- `user_label != NULL` 인 샘플이 100개 이상 모이면 학습 시작
- 학습된 모델은 `models/user_{id}.pkl` 에 저장
- 다음 세션부터 EEG 데이터에 `mlState` 라벨이 자동 부여됨

## 8. 문제 해결

**"Lost connection to MySQL"**
→ `db.py`에 `pool_pre_ping=True` 설정돼 있어서 자동 재연결됨. 그래도 발생하면 MySQL `wait_timeout` 늘리기.

**"Table doesn't exist"**
→ `python db.py` 다시 실행.

**자료가 리스트에 안 뜸**
→ `static/materials/서원고/2학년/영어/...` 경로 정확한지 확인 후 `python import_materials.py` 재실행.

**TGC(ThinkGear Connector)가 13854 포트에서 안 떠 있을 때**
→ `[EEG] 연결 실패` 로그가 5초마다 뜨지만 서버는 정상 동작. ThinkGear Connector 앱 실행 후 자동 재연결.
