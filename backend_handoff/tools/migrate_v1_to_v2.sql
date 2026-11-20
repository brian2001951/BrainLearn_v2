-- ════════════════════════════════════════════════════════════════════
--  예전(v1) brainlearn DB → 현재 계약(schema.sql) 구조로 옮기기  ※ 한 번만 실행
--
--  1) 예전 테이블을 통째로 brainlearn_old 로 옮긴다 (데이터 그대로 보관, 삭제 없음)
--  2) brainlearn 에 schema.sql 구조로 새 테이블을 만든다
--  3) 학습 자료는 seed_materials.sql 로 넣는다 (예전 번호 1~22 그대로 유지)
--  4) 사용자 · 세션 · 뇌파 샘플 · 오답노트를 새 컬럼에 맞게 변환해서 복사
--
--  옮기지 않는 것 (brainlearn_old 에 남아 있음)
--  - user_models : 예전 모델 파일 형식이 새 백엔드와 달라서 새로 학습해야 함
--  - coaching_logs : 새 계약에 없는 테이블 (비어 있었음)
--  - eeg_samples.user_label : 세션의 자가평가로 대신함
--
--  schema.sql · seed_materials.sql 내용이 이 파일 안에 이미 들어 있어서, 이 파일 하나만 실행하면 된다.
--  Workbench: File > Open SQL Script → 번개(⚡) 버튼으로 전체 실행
--  다시 실행하면 1단계에서 "brainlearn_old 이미 있음" 오류로 멈춘다 (데이터 보호용).
-- ════════════════════════════════════════════════════════════════════
SET NAMES utf8mb4;
SET time_zone = '+09:00';      -- 예전 TIMESTAMP 값을 한국 시간 DATETIME 으로 바꾸기 위함

-- ─── 1. 예전 테이블 보관 ─────────────────────────────────────────────
CREATE DATABASE brainlearn_old DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
RENAME TABLE
  brainlearn.coaching_logs TO brainlearn_old.coaching_logs,
  brainlearn.eeg_samples   TO brainlearn_old.eeg_samples,
  brainlearn.wrong_notes   TO brainlearn_old.wrong_notes,
  brainlearn.user_models   TO brainlearn_old.user_models,
  brainlearn.sessions      TO brainlearn_old.sessions,
  brainlearn.materials     TO brainlearn_old.materials,
  brainlearn.users         TO brainlearn_old.users;

-- ─── 2. 새 구조 (backend_handoff/schema.sql 과 동일) ─────────────────
ALTER DATABASE brainlearn DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE brainlearn;

-- ─── 사용자 ─────────────────────────────────────────────────────────
CREATE TABLE users (
  user_id            INT AUTO_INCREMENT PRIMARY KEY,
  username           VARCHAR(20)  NOT NULL,                 -- ^[A-Za-z0-9_]{4,20}$, 대소문자 무시 중복 금지
  password_hash      VARCHAR(255) NOT NULL,                 -- bcrypt 또는 werkzeug pbkdf2
  display_name       VARCHAR(20)  NOT NULL DEFAULT '',
  school             VARCHAR(40)  NOT NULL DEFAULT '',
  grade              TINYINT      NULL,                     -- 1|2|3|NULL
  daily_goal_minutes SMALLINT     NOT NULL DEFAULT 60,      -- 10~600
  session_minutes    SMALLINT     NOT NULL DEFAULT 30,      -- 10~120
  onboarded          BOOLEAN      NOT NULL DEFAULT FALSE,
  created_at         DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uq_users_username (username)                   -- collation이 _ci라 대소문자 무시
) ENGINE=InnoDB;

-- ─── 학습 자료 ──────────────────────────────────────────────────────
CREATE TABLE materials (
  material_id    INT AUTO_INCREMENT PRIMARY KEY,
  file_key       VARCHAR(255) NOT NULL,                     -- 원본 파일명. 재등록해도 id 유지용
  school         VARCHAR(40)  NOT NULL,
  grade          TINYINT      NOT NULL,
  subject        VARCHAR(20)  NOT NULL,
  textbook       VARCHAR(100) NOT NULL DEFAULT '',
  unit           VARCHAR(200) NOT NULL,
  category       VARCHAR(20)  NOT NULL,                     -- 본문학습|최다빈출|최다오답|최상위|예상문제
  title          VARCHAR(255) NOT NULL,
  file_path      VARCHAR(500) NOT NULL,                     -- 서버 기준 상대경로
  file_type      VARCHAR(10)  NOT NULL,                     -- pdf|image|hwp
  difficulty     TINYINT      NOT NULL,                     -- 1~4
  question_count SMALLINT     NULL,                         -- 모르면 NULL
  UNIQUE KEY uq_materials_key (file_key),
  KEY idx_materials_filter (school, grade, subject, unit, category)
) ENGINE=InnoDB;

-- ─── 학습 세션 ──────────────────────────────────────────────────────
CREATE TABLE sessions (
  session_id    INT AUTO_INCREMENT PRIMARY KEY,
  user_id       INT NOT NULL,
  material_id   INT NULL,                                   -- 자유 학습이면 NULL
  started_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  ended_at      DATETIME NULL,                              -- NULL = 진행 중 (사용자당 최대 1개)
  self_rating   ENUM('good','soso','bad') NULL,
  notes         VARCHAR(500) NOT NULL DEFAULT '',
  correct_count SMALLINT NULL,                              -- 둘 다 NULL이거나 둘 다 값
  total_count   SMALLINT NULL,                              -- 1~500, correct <= total
  CONSTRAINT fk_sessions_user FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE,
  CONSTRAINT fk_sessions_mat  FOREIGN KEY (material_id) REFERENCES materials(material_id) ON DELETE SET NULL,
  CONSTRAINT ck_score CHECK ((correct_count IS NULL AND total_count IS NULL)
                          OR (total_count BETWEEN 1 AND 500 AND correct_count BETWEEN 0 AND total_count)),
  KEY idx_sessions_user (user_id, started_at),
  KEY idx_sessions_open (user_id, ended_at)
) ENGINE=InnoDB;
-- 오답률은 저장하지 않는다. 항상 (total-correct)/total*100 으로 계산해서 응답한다.

-- ─── EEG 샘플 (1Hz) ─────────────────────────────────────────────────
CREATE TABLE eeg_samples (
  sample_id   BIGINT AUTO_INCREMENT PRIMARY KEY,
  session_id  INT    NOT NULL,
  ts          DOUBLE NOT NULL,                              -- Unix epoch 초
  attention   TINYINT UNSIGNED NOT NULL,
  meditation  TINYINT UNSIGNED NOT NULL,
  poor_signal TINYINT UNSIGNED NOT NULL,                    -- 0~200, 50 이상은 분석 제외
  delta INT UNSIGNED NOT NULL, theta INT UNSIGNED NOT NULL,
  low_alpha INT UNSIGNED NOT NULL, high_alpha INT UNSIGNED NOT NULL,
  low_beta INT UNSIGNED NOT NULL,  high_beta INT UNSIGNED NOT NULL,
  low_gamma INT UNSIGNED NOT NULL, high_gamma INT UNSIGNED NOT NULL,
  rule_label  ENUM('focus','relax','drowsy','unknown') NOT NULL,
  ml_label    ENUM('focus','relax','drowsy') NULL,          -- 개인화 모델 예측 (모델 없으면 NULL)
  CONSTRAINT fk_samples_session FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE,
  KEY idx_samples_session (session_id, ts)
) ENGINE=InnoDB;

-- ─── 오답노트 ───────────────────────────────────────────────────────
CREATE TABLE wrong_notes (
  wrongnote_id INT AUTO_INCREMENT PRIMARY KEY,
  user_id      INT NOT NULL,
  material_id  INT NULL,
  session_id   INT NULL,                                    -- 세션 삭제 시 NULL로 (노트는 남김)
  question_num SMALLINT NULL,
  eeg_state    ENUM('focus','relax','drowsy','unknown') NOT NULL DEFAULT 'unknown',
  attention    TINYINT UNSIGNED NOT NULL DEFAULT 0,         -- 0 = 미기록
  note         VARCHAR(300) NOT NULL DEFAULT '',
  is_resolved  BOOLEAN NOT NULL DEFAULT FALSE,
  created_at   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  resolved_at  DATETIME NULL,
  CONSTRAINT fk_wn_user    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE,
  CONSTRAINT fk_wn_mat     FOREIGN KEY (material_id) REFERENCES materials(material_id) ON DELETE SET NULL,
  CONSTRAINT fk_wn_session FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE SET NULL,
  KEY idx_wn_user (user_id, is_resolved, created_at)
) ENGINE=InnoDB;

-- ─── 개인화 모델 메타 ───────────────────────────────────────────────
CREATE TABLE user_models (
  model_id     INT AUTO_INCREMENT PRIMARY KEY,
  user_id      INT NOT NULL,
  model_path   VARCHAR(500) NOT NULL,                       -- models/user_{id}_{model_id}.pkl
  sessions     INT NOT NULL,                                -- 학습에 쓴 세션 수
  samples      INT NOT NULL,                                -- 학습에 쓴 유효 샘플(초) 수
  cv_accuracy  FLOAT NOT NULL,                              -- 세션 단위 교차검증 정확도 (0~100)
  classes      JSON NOT NULL,                               -- ["focus","relax","drowsy"]
  importance   JSON NOT NULL,                               -- [{"feature","label","value"}] 합 1.0
  trained_at   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  is_active    BOOLEAN NOT NULL DEFAULT TRUE,               -- 사용자당 활성 1개
  CONSTRAINT fk_models_user FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE,
  KEY idx_models_user (user_id, is_active)
) ENGINE=InnoDB;

-- ─── (클라우드 배포 시) EEG 브리지 기기 토큰 ─────────────────────────
CREATE TABLE device_tokens (
  token_id    INT AUTO_INCREMENT PRIMARY KEY,
  user_id     INT NOT NULL,
  token_hash  CHAR(64) NOT NULL,                            -- sha256(token). 원문은 저장하지 않음
  created_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  last_seen   DATETIME NULL,
  CONSTRAINT fk_tokens_user FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE,
  UNIQUE KEY uq_token (token_hash)
) ENGINE=InnoDB;

-- ─── 3. 사용자 ──────────────────────────────────────────────────────
-- 비밀번호가 없던 계정은 로그인 불가 표시('!')로 옮긴다. 이미 있는 해시(werkzeug scrypt, bcrypt)는 그대로.
INSERT INTO users (user_id, username, password_hash, display_name, onboarded, created_at)
SELECT user_id, LEFT(username, 20), COALESCE(password, '!'), LEFT(username, 20), TRUE, COALESCE(created_at, NOW())
FROM brainlearn_old.users;

-- ─── 4. 학습 자료 (backend_handoff/seed_materials.sql 과 동일) ───────
-- BrainLearn 학습 자료 시드 (backend_handoff/tools/gen_seed_materials.py 로 생성)
-- 자료 22개 · 예전 DB 번호 유지 22개
-- schema.sql 다음에 실행. 다시 실행해도 안전 (같은 file_key는 내용만 갱신).

INSERT INTO materials (material_id, file_key, school, grade, subject, textbook, unit, category, title, file_path, file_type, difficulty, question_count) VALUES
(1, '2022개정2026년_영어I_NE능률오선영_3과_본문10단계 워크북 1 본문해석지_단계별.pdf', '서원고', 2, '영어', '능률(오선영)', '3.Lets_Live_in_Harmony', '본문학습', '본문 워크북 1 · 본문해석지', 'static/materials/서원고/2학년/영어/3.Lets_Live_in_Harmony/2022개정2026년_영어I_NE능률오선영_3과_본문10단계 워크북 1 본문해석지_단계별.pdf', 'pdf', 1, NULL),
(2, '2022개정2026년_영어I_NE능률오선영_3과_본문10단계 워크북 2 빈칸연습우리말_단계별.pdf', '서원고', 2, '영어', '능률(오선영)', '3.Lets_Live_in_Harmony', '본문학습', '본문 워크북 2 · 빈칸연습우리말', 'static/materials/서원고/2학년/영어/3.Lets_Live_in_Harmony/2022개정2026년_영어I_NE능률오선영_3과_본문10단계 워크북 2 빈칸연습우리말_단계별.pdf', 'pdf', 1, NULL),
(3, '2022개정2026년_영어I_NE능률오선영_3과_본문10단계 워크북 3 빈칸연습영문_단계별.pdf', '서원고', 2, '영어', '능률(오선영)', '3.Lets_Live_in_Harmony', '본문학습', '본문 워크북 3 · 빈칸연습영문', 'static/materials/서원고/2학년/영어/3.Lets_Live_in_Harmony/2022개정2026년_영어I_NE능률오선영_3과_본문10단계 워크북 3 빈칸연습영문_단계별.pdf', 'pdf', 1, NULL),
(4, '2022개정2026년_영어I_NE능률오선영_3과_본문10단계 워크북 4 해석연습_단계별.pdf', '서원고', 2, '영어', '능률(오선영)', '3.Lets_Live_in_Harmony', '본문학습', '본문 워크북 4 · 해석연습', 'static/materials/서원고/2학년/영어/3.Lets_Live_in_Harmony/2022개정2026년_영어I_NE능률오선영_3과_본문10단계 워크북 4 해석연습_단계별.pdf', 'pdf', 1, NULL),
(5, '2022개정2026년_영어I_NE능률오선영_3과_본문10단계 워크북 5 동사형 연습_단계별.pdf', '서원고', 2, '영어', '능률(오선영)', '3.Lets_Live_in_Harmony', '본문학습', '본문 워크북 5 · 동사형 연습', 'static/materials/서원고/2학년/영어/3.Lets_Live_in_Harmony/2022개정2026년_영어I_NE능률오선영_3과_본문10단계 워크북 5 동사형 연습_단계별.pdf', 'pdf', 1, NULL),
(6, '2022개정2026년_영어I_NE능률오선영_3과_본문10단계 워크북 6 어법 선택형 연습_단계별.pdf', '서원고', 2, '영어', '능률(오선영)', '3.Lets_Live_in_Harmony', '본문학습', '본문 워크북 6 · 어법 선택형 연습', 'static/materials/서원고/2학년/영어/3.Lets_Live_in_Harmony/2022개정2026년_영어I_NE능률오선영_3과_본문10단계 워크북 6 어법 선택형 연습_단계별.pdf', 'pdf', 1, NULL),
(7, '2022개정2026년_영어I_NE능률오선영_3과_본문10단계 워크북 7 어색한 곳 찾기 연습_단계별.pdf', '서원고', 2, '영어', '능률(오선영)', '3.Lets_Live_in_Harmony', '본문학습', '본문 워크북 7 · 어색한 곳 찾기 연습', 'static/materials/서원고/2학년/영어/3.Lets_Live_in_Harmony/2022개정2026년_영어I_NE능률오선영_3과_본문10단계 워크북 7 어색한 곳 찾기 연습_단계별.pdf', 'pdf', 1, NULL),
(8, '2022개정2026년_영어I_NE능률오선영_3과_본문10단계 워크북 8 순서배열 연습_단계별.pdf', '서원고', 2, '영어', '능률(오선영)', '3.Lets_Live_in_Harmony', '본문학습', '본문 워크북 8 · 순서배열 연습', 'static/materials/서원고/2학년/영어/3.Lets_Live_in_Harmony/2022개정2026년_영어I_NE능률오선영_3과_본문10단계 워크북 8 순서배열 연습_단계별.pdf', 'pdf', 1, NULL),
(9, '2022개정2026년_영어I_NE능률오선영_3과_본문10단계 워크북 9 영작 연습_단계별.pdf', '서원고', 2, '영어', '능률(오선영)', '3.Lets_Live_in_Harmony', '본문학습', '본문 워크북 9 · 영작 연습', 'static/materials/서원고/2학년/영어/3.Lets_Live_in_Harmony/2022개정2026년_영어I_NE능률오선영_3과_본문10단계 워크북 9 영작 연습_단계별.pdf', 'pdf', 1, NULL),
(10, '2022개정2026년_영어I_NE능률오선영_3과_예상문제 1회.pdf', '서원고', 2, '영어', '능률(오선영)', '3.Lets_Live_in_Harmony', '예상문제', '3과 예상문제 1회', 'static/materials/서원고/2학년/영어/3.Lets_Live_in_Harmony/2022개정2026년_영어I_NE능률오선영_3과_예상문제 1회.pdf', 'pdf', 3, NULL),
(11, '2022개정2026년_영어I_NE능률오선영_3과_예상문제 2회.pdf', '서원고', 2, '영어', '능률(오선영)', '3.Lets_Live_in_Harmony', '예상문제', '3과 예상문제 2회', 'static/materials/서원고/2학년/영어/3.Lets_Live_in_Harmony/2022개정2026년_영어I_NE능률오선영_3과_예상문제 2회.pdf', 'pdf', 3, NULL),
(12, '2022개정2026년_영어I_NE능률오선영_3과_예상문제 3회.pdf', '서원고', 2, '영어', '능률(오선영)', '3.Lets_Live_in_Harmony', '예상문제', '3과 예상문제 3회', 'static/materials/서원고/2학년/영어/3.Lets_Live_in_Harmony/2022개정2026년_영어I_NE능률오선영_3과_예상문제 3회.pdf', 'pdf', 3, NULL),
(13, '2022개정2026년_영어I_NE능률오선영_3과_예상문제 4회.pdf', '서원고', 2, '영어', '능률(오선영)', '3.Lets_Live_in_Harmony', '예상문제', '3과 예상문제 4회', 'static/materials/서원고/2학년/영어/3.Lets_Live_in_Harmony/2022개정2026년_영어I_NE능률오선영_3과_예상문제 4회.pdf', 'pdf', 3, NULL),
(14, '[본문학습] 3.Lets Live in Harmony_능률오선영_영어Ⅰ_step1.단어장.pdf', '서원고', 2, '영어', '능률(오선영)', '3.Lets_Live_in_Harmony', '본문학습', 'Let''s Live in Harmony · Step1 단어장', 'static/materials/서원고/2학년/영어/3.Lets_Live_in_Harmony/[본문학습] 3.Lets Live in Harmony_능률오선영_영어Ⅰ_step1.단어장.pdf', 'pdf', 1, NULL),
(15, '[본문학습] 3.Lets Live in Harmony_능률오선영_영어Ⅰ_step6.영작하기.pdf', '서원고', 2, '영어', '능률(오선영)', '3.Lets_Live_in_Harmony', '본문학습', 'Let''s Live in Harmony · Step6 영작하기', 'static/materials/서원고/2학년/영어/3.Lets_Live_in_Harmony/[본문학습] 3.Lets Live in Harmony_능률오선영_영어Ⅰ_step6.영작하기.pdf', 'pdf', 1, NULL),
(16, '[최다빈출 공략] 3.Lets Live in Harmony01_능률오선영 영어Ⅰ 20문제 Q.pdf', '서원고', 2, '영어', '능률(오선영)', '3.Lets_Live_in_Harmony', '최다빈출', 'Let''s Live in Harmony · 01회 (20문항)', 'static/materials/서원고/2학년/영어/3.Lets_Live_in_Harmony/[최다빈출 공략] 3.Lets Live in Harmony01_능률오선영 영어Ⅰ 20문제 Q.pdf', 'pdf', 2, 20),
(17, '[최다빈출 공략] 3.Lets Live in Harmony02_능률오선영 영어Ⅰ 20문제 Q.pdf', '서원고', 2, '영어', '능률(오선영)', '3.Lets_Live_in_Harmony', '최다빈출', 'Let''s Live in Harmony · 02회 (20문항)', 'static/materials/서원고/2학년/영어/3.Lets_Live_in_Harmony/[최다빈출 공략] 3.Lets Live in Harmony02_능률오선영 영어Ⅰ 20문제 Q.pdf', 'pdf', 2, 20),
(18, '[최다빈출 공략] 3.Lets Live in Harmony03_능률오선영 영어Ⅰ 20문제 Q.pdf', '서원고', 2, '영어', '능률(오선영)', '3.Lets_Live_in_Harmony', '최다빈출', 'Let''s Live in Harmony · 03회 (20문항)', 'static/materials/서원고/2학년/영어/3.Lets_Live_in_Harmony/[최다빈출 공략] 3.Lets Live in Harmony03_능률오선영 영어Ⅰ 20문제 Q.pdf', 'pdf', 2, 20),
(19, '[최다오답 공략] 3.Lets Live in Harmony01_능률오선영 영어Ⅰ 20문제 Q.pdf', '서원고', 2, '영어', '능률(오선영)', '3.Lets_Live_in_Harmony', '최다오답', 'Let''s Live in Harmony · 01회 (20문항)', 'static/materials/서원고/2학년/영어/3.Lets_Live_in_Harmony/[최다오답 공략] 3.Lets Live in Harmony01_능률오선영 영어Ⅰ 20문제 Q.pdf', 'pdf', 3, 20),
(20, '[최다오답 공략] 3.Lets Live in Harmony02_능률오선영 영어Ⅰ 20문제 Q.pdf', '서원고', 2, '영어', '능률(오선영)', '3.Lets_Live_in_Harmony', '최다오답', 'Let''s Live in Harmony · 02회 (20문항)', 'static/materials/서원고/2학년/영어/3.Lets_Live_in_Harmony/[최다오답 공략] 3.Lets Live in Harmony02_능률오선영 영어Ⅰ 20문제 Q.pdf', 'pdf', 3, 20),
(21, '[최상위 공략] 3.Lets Live in Harmony01_능률오선영 영어Ⅰ 15문제 Q.pdf', '서원고', 2, '영어', '능률(오선영)', '3.Lets_Live_in_Harmony', '최상위', 'Let''s Live in Harmony · 01회 (15문항)', 'static/materials/서원고/2학년/영어/3.Lets_Live_in_Harmony/[최상위 공략] 3.Lets Live in Harmony01_능률오선영 영어Ⅰ 15문제 Q.pdf', 'pdf', 4, 15),
(22, '[최상위 공략] 3.Lets Live in Harmony02_능률오선영 영어Ⅰ 15문제 Q.pdf', '서원고', 2, '영어', '능률(오선영)', '3.Lets_Live_in_Harmony', '최상위', 'Let''s Live in Harmony · 02회 (15문항)', 'static/materials/서원고/2학년/영어/3.Lets_Live_in_Harmony/[최상위 공략] 3.Lets Live in Harmony02_능률오선영 영어Ⅰ 15문제 Q.pdf', 'pdf', 4, 15)
AS new ON DUPLICATE KEY UPDATE school=new.school, grade=new.grade, subject=new.subject, textbook=new.textbook, unit=new.unit, category=new.category, title=new.title, file_path=new.file_path, file_type=new.file_type, difficulty=new.difficulty, question_count=new.question_count;

-- ─── 5. 세션 ────────────────────────────────────────────────────────
-- 끝나지 않은 채 남은 세션은 마지막 뇌파 샘플 시점(없으면 시작 시각)으로 종료 처리한다.
-- 그대로 두면 "진행 중 세션은 사용자당 1개" 규칙 때문에 새 세션을 시작할 수 없다.
INSERT INTO sessions (session_id, user_id, material_id, started_at, ended_at, self_rating, notes, correct_count, total_count)
SELECT s.session_id, s.user_id,
       IF(s.material_id IN (SELECT material_id FROM materials), s.material_id, NULL),
       s.started_at,
       COALESCE(s.ended_at,
                TIMESTAMPADD(SECOND, GREATEST((SELECT COUNT(*) FROM brainlearn_old.eeg_samples e WHERE e.session_id = s.session_id) - 1, 0), s.started_at)),
       IF(s.self_rating IN ('good', 'soso', 'bad'), s.self_rating, NULL),
       LEFT(COALESCE(s.notes, ''), 500),
       NULL, NULL                                   -- 예전 버전엔 성적 입력이 없었음
FROM brainlearn_old.sessions s
WHERE s.user_id IN (SELECT user_id FROM users);

-- ─── 6. 뇌파 샘플 ───────────────────────────────────────────────────
-- 예전 timestamp 컬럼은 FLOAT 라 정밀도가 깨져 있어서(세션 전체가 같은 값) 세션 시작 시각 + 1초 간격으로 다시 만든다.
INSERT INTO eeg_samples (session_id, ts, attention, meditation, poor_signal,
                         delta, theta, low_alpha, high_alpha, low_beta, high_beta, low_gamma, high_gamma,
                         rule_label, ml_label)
SELECT e.session_id,
       UNIX_TIMESTAMP(s.started_at) + ROW_NUMBER() OVER (PARTITION BY e.session_id ORDER BY e.sample_id) - 1,
       LEAST(GREATEST(COALESCE(e.attention, 0), 0), 100),
       LEAST(GREATEST(COALESCE(e.meditation, 0), 0), 100),
       LEAST(GREATEST(COALESCE(e.poor_signal, 200), 0), 200),
       GREATEST(ROUND(COALESCE(e.delta, 0)), 0),      GREATEST(ROUND(COALESCE(e.theta, 0)), 0),
       GREATEST(ROUND(COALESCE(e.low_alpha, 0)), 0),  GREATEST(ROUND(COALESCE(e.high_alpha, 0)), 0),
       GREATEST(ROUND(COALESCE(e.low_beta, 0)), 0),   GREATEST(ROUND(COALESCE(e.high_beta, 0)), 0),
       GREATEST(ROUND(COALESCE(e.low_gamma, 0)), 0),  GREATEST(ROUND(COALESCE(e.high_gamma, 0)), 0),
       IF(e.rule_label IN ('focus', 'relax', 'drowsy'), e.rule_label, 'unknown'),
       IF(e.ml_label IN ('focus', 'relax', 'drowsy'), e.ml_label, NULL)
FROM brainlearn_old.eeg_samples e
JOIN brainlearn_old.sessions s ON s.session_id = e.session_id
WHERE e.session_id IN (SELECT session_id FROM sessions)
ORDER BY e.session_id, e.sample_id;

-- ─── 7. 오답노트 ────────────────────────────────────────────────────
INSERT INTO wrong_notes (wrongnote_id, user_id, material_id, session_id, question_num, eeg_state, attention, note,
                         is_resolved, created_at, resolved_at)
SELECT w.wrongnote_id, w.user_id,
       IF(w.material_id IN (SELECT material_id FROM materials), w.material_id, NULL),
       IF(w.session_id IN (SELECT session_id FROM sessions), w.session_id, NULL),
       IF(w.question_num BETWEEN 1 AND 500, w.question_num, NULL),
       IF(w.eeg_state_at_wrong IN ('focus', 'relax', 'drowsy'), w.eeg_state_at_wrong, 'unknown'),
       LEAST(GREATEST(COALESCE(w.attention_at_wrong, 0), 0), 100),
       LEFT(COALESCE(w.note, ''), 300),
       COALESCE(w.is_resolved, 0) <> 0,
       COALESCE(w.created_at, NOW()),
       IF(COALESCE(w.is_resolved, 0) <> 0, COALESCE(w.created_at, NOW()), NULL)
FROM brainlearn_old.wrong_notes w
WHERE w.user_id IN (SELECT user_id FROM users);

-- ─── 8. 결과 확인 ───────────────────────────────────────────────────
SELECT 'users' AS t, (SELECT COUNT(*) FROM brainlearn_old.users) AS before_cnt, (SELECT COUNT(*) FROM users) AS after_cnt
UNION ALL SELECT 'materials',   (SELECT COUNT(*) FROM brainlearn_old.materials),   (SELECT COUNT(*) FROM materials)
UNION ALL SELECT 'sessions',    (SELECT COUNT(*) FROM brainlearn_old.sessions),    (SELECT COUNT(*) FROM sessions)
UNION ALL SELECT 'eeg_samples', (SELECT COUNT(*) FROM brainlearn_old.eeg_samples), (SELECT COUNT(*) FROM eeg_samples)
UNION ALL SELECT 'wrong_notes', (SELECT COUNT(*) FROM brainlearn_old.wrong_notes), (SELECT COUNT(*) FROM wrong_notes);
