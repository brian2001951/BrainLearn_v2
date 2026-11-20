# DB 준비하기 (팀원용)

BrainLearn 백엔드가 쓰는 MySQL DB를 **내 PC에 처음부터** 만드는 방법이에요. 10분이면 끝나요.
DB 구조는 `schema.sql`, 학습 자료 목록은 `seed_materials.sql` 하나씩이라 둘만 실행하면 돼요.

> DB는 각자 PC에 따로 있어요. 내가 넣은 데이터가 다른 사람 PC에 자동으로 생기지 않아요.
> 시연은 **시연용 PC 한 대**의 DB를 기준으로 해요.

---

## 1. MySQL 8 설치

- https://dev.mysql.com/downloads/installer/ → **MySQL Installer for Windows**
- 설치 유형은 `Server only` 또는 `Developer Default` (Workbench 포함)
- 설치 중 정한 **root 비밀번호**는 꼭 기억해 두기

## 2. DB 만들기 + 학습 자료 넣기

### Workbench로 (클릭만)
1. Workbench 실행 → `Local instance MySQL80` 접속
2. **File → Open SQL Script** → `backend_handoff/schema.sql` 열기 → 번개(⚡) 버튼으로 실행
3. 같은 방법으로 `backend_handoff/seed_materials.sql` 실행
4. 왼쪽 Schemas 새로고침 → `brainlearn` 아래 테이블 7개가 보이면 성공

### 명령어로 (프로젝트 폴더에서)
```
mysql -u root -p --default-character-set=utf8mb4 < backend_handoff/schema.sql
mysql -u root -p --default-character-set=utf8mb4 < backend_handoff/seed_materials.sql
```

확인:
```sql
SELECT COUNT(*) FROM brainlearn.materials;   -- 22 이 나와야 함
```

## 3. 백엔드 전용 계정 만들기 (권장)

root로 접속하는 대신 앱 전용 계정을 쓰면 실수로 다른 DB를 건드릴 일이 없어요.
비밀번호는 **본인이 정한 값**으로 바꾸고, 어디에도 공유하지 마세요.

```sql
CREATE USER 'brainlearn'@'localhost' IDENTIFIED BY '여기에_내_비밀번호';
GRANT ALL PRIVILEGES ON brainlearn.* TO 'brainlearn'@'localhost';
FLUSH PRIVILEGES;
```

## 4. 백엔드 연결 설정

비밀번호는 코드에 쓰지 말고 프로젝트 폴더의 `.env` 파일에 둬요. `.env`는 `.gitignore`에 들어 있어서 GitHub에 안 올라가요.

```
DB_URL=mysql+pymysql://brainlearn:여기에_내_비밀번호@localhost:3306/brainlearn?charset=utf8mb4
SECRET_KEY=아무_긴_랜덤_문자열
```

## 5. 다 됐는지 확인

백엔드를 켠 뒤:
```
python backend_handoff/contract_test.py --base http://localhost:5000
```
`전부 통과`가 나오면 프론트와 연동 끝이에요. 처음에는 `--only auth,pages`처럼 나눠서 돌려도 돼요.

---

## 자주 묻는 것

**학습 자료 PDF를 추가했어요.**
`static/materials/...` 폴더에 넣고 아래 명령으로 시드를 다시 만든 뒤 실행하면 돼요. 이미 있는 자료는 번호가 그대로 유지돼요.
```
python backend_handoff/tools/gen_seed_materials.py > backend_handoff/seed_materials.sql
```

**한글이 `???`로 보여요.**
명령어에 `--default-character-set=utf8mb4`를 빠뜨렸거나, DB를 `schema.sql` 없이 직접 만든 경우예요. DB를 지우고 2단계부터 다시 하세요.

**DB를 처음 상태로 되돌리고 싶어요.**
```sql
DROP DATABASE brainlearn;
```

**예전에 만든 DB인데 `schema.sql`이 바뀌었대요.**
서버(`app.py`)가 켜질 때 빠진 컬럼을 스스로 추가해요(`db.ensure_schema` — 예: `user_models.metrics`). 서버 창에 `[DB] 스키마 보정: ...` 이 한 번 찍히면 끝이에요. 직접 ALTER 를 돌릴 필요가 없어요.
그다음 2단계를 다시 실행.

**다른 사람 PC의 데이터를 받고 싶어요.**
보내는 쪽에서 Workbench **Server → Data Export**(Self-Contained File, Include Create Schema 체크)로 파일을 만들어 카톡·드라이브로 직접 전달하세요.
받는 쪽은 **Server → Data Import**로 불러오면 돼요. 이 파일에는 계정 비밀번호 해시가 들어 있으니 **GitHub에는 올리지 마세요.**

**예전 버전 DB(v1)를 쓰고 있었어요.**
`tools/migrate_v1_to_v2.sql`이 예전 구조를 지금 구조로 옮겨줘요(예전 데이터는 `brainlearn_old`에 그대로 남음).
새로 시작하는 사람은 필요 없어요.
