-- ════════════════════════════════════════════════════════════════════
--  BrainLearn MySQL 스키마 (MySQL 8.0+, utf8mb4)
--  API_CONTRACT.md 의 모든 응답을 이 테이블들로 만들 수 있게 설계했다.
--  SQLAlchemy 모델을 직접 짜도 되지만, 컬럼 이름·타입은 이 파일과 맞춘다.
-- ════════════════════════════════════════════════════════════════════

CREATE DATABASE IF NOT EXISTS brainlearn DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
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
  metrics      JSON NULL,                                   -- 교차검증 상세 {feature_version, window_accuracy, baseline_accuracy, confusion, ...}
                                                            -- (예전 DB에는 서버가 켜질 때 자동으로 추가된다: db.ensure_schema)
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
