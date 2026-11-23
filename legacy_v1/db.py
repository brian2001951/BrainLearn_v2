"""
BrainLearn DB 모듈 (MySQL + SQLAlchemy)
"""

import os
import time
import bcrypt
from datetime import datetime, timedelta
from sqlalchemy import (
    create_engine, Column, Integer, String, Text, Float,
    Boolean, TIMESTAMP, ForeignKey, Index, func, and_
)
from sqlalchemy.orm import declarative_base, sessionmaker, scoped_session

# ─── 접속 설정 ──────────────────────────────────────────────
# 비밀번호는 코드에 두지 않는다. 환경변수 DB_URL 로만 받는다 (backend_handoff/DB_SETUP.md 4단계).
DB_URL = os.environ.get('DB_URL')
if not DB_URL:
    raise RuntimeError("환경변수 DB_URL 이 없어요. 예) mysql+pymysql://brainlearn:비밀번호@localhost:3306/brainlearn?charset=utf8mb4")

engine = create_engine(
    DB_URL,
    pool_size=10,
    pool_recycle=3600,
    pool_pre_ping=True,
    echo=False,
)
SessionLocal = scoped_session(sessionmaker(bind=engine, autoflush=False))
Base = declarative_base()


# ─── 모델 정의 ──────────────────────────────────────────────
class User(Base):
    __tablename__ = 'users'
    user_id    = Column(Integer, primary_key=True, autoincrement=True)
    username   = Column(String(50), unique=True, nullable=False)
    password   = Column(String(255))
    created_at = Column(TIMESTAMP, server_default=func.current_timestamp())
    __table_args__ = ({'mysql_charset': 'utf8mb4'},)


class Material(Base):
    __tablename__ = 'materials'
    material_id = Column(Integer, primary_key=True, autoincrement=True)
    school      = Column(String(50))
    grade       = Column(Integer)
    subject     = Column(String(20))
    textbook    = Column(String(100))
    unit        = Column(String(200))
    category    = Column(String(20))
    title       = Column(String(255))
    file_path   = Column(String(500))
    file_type   = Column(String(10))
    difficulty  = Column(Integer)

    __table_args__ = (
        Index('idx_materials_filter', 'school', 'grade', 'subject', 'unit', 'category'),
        {'mysql_charset': 'utf8mb4'},
    )


class Session(Base):
    __tablename__ = 'sessions'
    session_id  = Column(Integer, primary_key=True, autoincrement=True)
    user_id     = Column(Integer, ForeignKey('users.user_id'), nullable=False)
    material_id = Column(Integer, ForeignKey('materials.material_id'))
    started_at  = Column(TIMESTAMP, server_default=func.current_timestamp())
    ended_at    = Column(TIMESTAMP, nullable=True)
    self_rating = Column(String(10))   # good / soso / bad
    notes       = Column(Text)

    __table_args__ = (
        Index('idx_sessions_user', 'user_id', 'started_at'),
        {'mysql_charset': 'utf8mb4'},
    )


class EEGSample(Base):
    __tablename__ = 'eeg_samples'
    sample_id   = Column(Integer, primary_key=True, autoincrement=True)
    session_id  = Column(Integer, ForeignKey('sessions.session_id'), nullable=False)
    timestamp   = Column(Float, nullable=False)
    attention   = Column(Integer)
    meditation  = Column(Integer)
    poor_signal = Column(Integer)
    delta       = Column(Float)
    theta       = Column(Float)
    low_alpha   = Column(Float)
    high_alpha  = Column(Float)
    low_beta    = Column(Float)
    high_beta   = Column(Float)
    low_gamma   = Column(Float)
    high_gamma  = Column(Float)
    rule_label  = Column(String(20))
    user_label  = Column(String(20))
    ml_label    = Column(String(20))

    __table_args__ = (
        Index('idx_eeg_session', 'session_id', 'timestamp'),
        {'mysql_charset': 'utf8mb4'},
    )


class UserModel(Base):
    __tablename__ = 'user_models'
    model_id     = Column(Integer, primary_key=True, autoincrement=True)
    user_id      = Column(Integer, ForeignKey('users.user_id'), nullable=False)
    model_path   = Column(String(500))
    sample_count = Column(Integer)
    accuracy     = Column(Float)
    trained_at   = Column(TIMESTAMP, server_default=func.current_timestamp())
    is_active    = Column(Boolean, default=True)

    __table_args__ = (
        Index('idx_models_user', 'user_id', 'is_active'),
        {'mysql_charset': 'utf8mb4'},
    )


class CoachingLog(Base):
    __tablename__ = 'coaching_logs'
    log_id        = Column(Integer, primary_key=True, autoincrement=True)
    session_id    = Column(Integer, ForeignKey('sessions.session_id'), nullable=False)
    timestamp     = Column(TIMESTAMP, server_default=func.current_timestamp())
    trigger_state = Column(String(20))
    message       = Column(Text)
    __table_args__ = ({'mysql_charset': 'utf8mb4'},)


class WrongNote(Base):
    __tablename__ = 'wrong_notes'
    wrongnote_id       = Column(Integer, primary_key=True, autoincrement=True)
    user_id            = Column(Integer, ForeignKey('users.user_id'), nullable=False)
    material_id        = Column(Integer, ForeignKey('materials.material_id'), nullable=True)
    session_id         = Column(Integer, ForeignKey('sessions.session_id'), nullable=True)
    question_num       = Column(Integer, nullable=True)
    eeg_state_at_wrong = Column(String(20))   # focus / relax / drowsy
    attention_at_wrong = Column(Integer)
    note               = Column(Text)
    is_resolved        = Column(Boolean, default=False)
    created_at         = Column(TIMESTAMP, server_default=func.current_timestamp())

    __table_args__ = (
        Index('idx_wrongnote_user', 'user_id', 'is_resolved'),
        {'mysql_charset': 'utf8mb4'},
    )


# ─── 초기화 ────────────────────────────────────────────────
def init_db():
    Base.metadata.create_all(engine)
    s = SessionLocal()
    try:
        print("[DB] 연결 성공 및 초기화 완료")
    finally:
        s.close()


# ─── 회원가입 / 로그인 ─────────────────────────────────────
def create_user(username, password):
    s = SessionLocal()
    try:
        if s.query(User).filter_by(username=username).first():
            return None
        hashed = bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt())
        user = User(username=username, password=hashed.decode('utf-8'))
        s.add(user); s.commit()
        return user.user_id
    finally:
        s.close()


def verify_user(username, password):
    s = SessionLocal()
    try:
        user = s.query(User).filter_by(username=username).first()
        if not user or not user.password:
            return None
        if bcrypt.checkpw(password.encode('utf-8'), user.password.encode('utf-8')):
            return {'user_id': user.user_id, 'username': user.username}
        return None
    finally:
        s.close()


# ─── CRUD: 세션 ────────────────────────────────────────────
def get_latest_open_session(user_id):
    """미종료 세션 중 가장 최근 것 반환 (서버 재시작 후 복구용)"""
    s = SessionLocal()
    try:
        sess = (s.query(Session)
                  .filter(Session.user_id == user_id)
                  .filter(Session.ended_at.is_(None))
                  .order_by(Session.started_at.desc())
                  .first())
        return sess.session_id if sess else None
    finally:
        s.close()


def start_session(user_id, material_id=None):
    s = SessionLocal()
    try:
        sess = Session(user_id=user_id, material_id=material_id)
        s.add(sess); s.commit()
        return sess.session_id
    finally:
        s.close()


def end_session(session_id, self_rating=None, notes=None):
    s = SessionLocal()
    try:
        sess = s.query(Session).filter_by(session_id=session_id).first()
        if not sess: return
        sess.ended_at = datetime.now()
        sess.self_rating = self_rating
        sess.notes = notes
        s.commit()
    finally:
        s.close()


def get_recent_sessions(user_id, limit=10):
    """최근 세션 목록 (material 정보 포함)"""
    s = SessionLocal()
    try:
        rows = (s.query(Session, Material)
                  .outerjoin(Material, Session.material_id == Material.material_id)
                  .filter(Session.user_id == user_id)
                  .filter(Session.ended_at.isnot(None))
                  .order_by(Session.started_at.desc())
                  .limit(limit).all())
        result = []
        for sess, mat in rows:
            d = _to_dict(sess)
            d['material_title'] = mat.title if mat else None
            d['material_category'] = mat.category if mat else None
            # 학습 시간 계산 (초)
            if sess.ended_at and sess.started_at:
                delta = sess.ended_at - sess.started_at
                d['duration_seconds'] = int(delta.total_seconds())
            else:
                d['duration_seconds'] = 0
            result.append(d)
        return result
    finally:
        s.close()


# ─── CRUD: EEG 샘플 ────────────────────────────────────────
def insert_eeg_sample(session_id, eeg_state):
    s = SessionLocal()
    try:
        p = eeg_state.get("eegPower", {})
        sample = EEGSample(
            session_id=session_id,
            timestamp=time.time(),
            attention=eeg_state.get("attention", 0),
            meditation=eeg_state.get("meditation", 0),
            poor_signal=eeg_state.get("poorSignalLevel", 200),
            delta=p.get("delta", 0),        theta=p.get("theta", 0),
            low_alpha=p.get("lowAlpha", 0), high_alpha=p.get("highAlpha", 0),
            low_beta=p.get("lowBeta", 0),   high_beta=p.get("highBeta", 0),
            low_gamma=p.get("lowGamma", 0), high_gamma=p.get("highGamma", 0),
            rule_label=eeg_state.get("cognitiveState", "unknown"),
            ml_label=eeg_state.get("mlState"),
        )
        s.add(sample); s.commit()
    finally:
        s.close()


def get_session_samples(session_id, limit=300):
    s = SessionLocal()
    try:
        rows = (s.query(EEGSample)
                  .filter_by(session_id=session_id)
                  .order_by(EEGSample.timestamp.desc())
                  .limit(limit).all())
        rows.reverse()
        return [_to_dict(r) for r in rows]
    finally:
        s.close()


def get_session_summary(session_id):
    """리포트용 집계: 상태별 비율 + 평균 집중도"""
    s = SessionLocal()
    try:
        # 세션 기본 정보
        sess = s.query(Session).filter_by(session_id=session_id).first()
        if not sess:
            return {}

        rows = (s.query(EEGSample.rule_label,
                        func.count().label('cnt'),
                        func.avg(EEGSample.attention).label('avg_att'))
                 .filter(EEGSample.session_id == session_id)
                 .filter(EEGSample.poor_signal < 50)
                 .group_by(EEGSample.rule_label).all())
        total = sum(r.cnt for r in rows) or 1
        by_state = {r.rule_label: {
            'count': r.cnt,
            'ratio': round(r.cnt/total*100, 1),
            'avg_attention': round(float(r.avg_att or 0), 1)
        } for r in rows}

        duration = 0
        if sess.ended_at and sess.started_at:
            duration = int((sess.ended_at - sess.started_at).total_seconds())

        return {
            'session_id': session_id,
            'total': total,
            'by_state': by_state,
            'self_rating': sess.self_rating,
            'duration_seconds': duration,
            'started_at': str(sess.started_at),
            'ended_at': str(sess.ended_at) if sess.ended_at else None,
        }
    finally:
        s.close()


# ─── 소프트 라벨링 ─────────────────────────────────────────
def map_rating_to_labels(session_id, rating):
    s = SessionLocal()
    try:
        rows = (s.query(EEGSample)
                 .filter(EEGSample.session_id == session_id)
                 .filter(EEGSample.poor_signal < 50).all())
        if not rows: return 0

        if rating == 'good':
            atts = sorted(r.attention for r in rows)
            median = atts[len(atts)//2]
            for r in rows:
                r.user_label = 'focus' if r.attention >= median else 'relax'
        elif rating == 'soso':
            for r in rows: r.user_label = 'relax'
        elif rating == 'bad':
            for r in rows: r.user_label = 'drowsy'
        else:
            return 0
        s.commit()
        return len(rows)
    finally:
        s.close()


# ─── CRUD: 자료 ────────────────────────────────────────────
def list_materials(school=None, grade=None, subject=None,
                   unit=None, category=None):
    s = SessionLocal()
    try:
        q = s.query(Material)
        if school:   q = q.filter(Material.school == school)
        if grade:    q = q.filter(Material.grade == grade)
        if subject:  q = q.filter(Material.subject == subject)
        if unit:     q = q.filter(Material.unit == unit)
        if category: q = q.filter(Material.category == category)
        q = q.order_by(Material.difficulty, Material.material_id)
        return [_to_dict(r) for r in q.all()]
    finally:
        s.close()


def list_materials_by_difficulty(difficulties, limit=5):
    """난이도 목록으로 자료 필터링 (랜덤 순서로 다양하게)"""
    import random as _random
    s = SessionLocal()
    try:
        q = s.query(Material).filter(Material.difficulty.in_(difficulties))
        all_items = [_to_dict(r) for r in q.all()]
        _random.shuffle(all_items)
        return all_items[:limit]
    finally:
        s.close()


def list_materials_by_ids(material_ids, limit=5):
    """ID 목록으로 자료 조회"""
    if not material_ids:
        return []
    s = SessionLocal()
    try:
        q = s.query(Material).filter(Material.material_id.in_(material_ids)).limit(limit)
        return [_to_dict(r) for r in q.all()]
    finally:
        s.close()


def get_material(material_id):
    s = SessionLocal()
    try:
        m = s.query(Material).filter_by(material_id=material_id).first()
        return _to_dict(m) if m else None
    finally:
        s.close()


def insert_material(**kwargs):
    s = SessionLocal()
    try:
        if s.query(Material).filter_by(file_path=kwargs.get('file_path')).first():
            return None
        m = Material(**kwargs)
        s.add(m); s.commit()
        return m.material_id
    finally:
        s.close()


# ─── CRUD: 모델 메타 ───────────────────────────────────────
def save_model_meta(user_id, model_path, sample_count, accuracy):
    s = SessionLocal()
    try:
        s.query(UserModel).filter_by(user_id=user_id, is_active=True)\
                           .update({'is_active': False})
        m = UserModel(
            user_id=user_id, model_path=model_path,
            sample_count=sample_count, accuracy=accuracy, is_active=True
        )
        s.add(m); s.commit()
    finally:
        s.close()


def get_active_model(user_id):
    s = SessionLocal()
    try:
        m = (s.query(UserModel)
              .filter_by(user_id=user_id, is_active=True)
              .order_by(UserModel.trained_at.desc()).first())
        return _to_dict(m) if m else None
    finally:
        s.close()


# ─── 대시보드 통계 ─────────────────────────────────────────
def get_dashboard_stats(user_id):
    """대시보드용 통합 통계"""
    s = SessionLocal()
    try:
        # 전체 세션 수
        total_sessions = s.query(func.count(Session.session_id))\
                          .filter(Session.user_id == user_id)\
                          .filter(Session.ended_at.isnot(None)).scalar() or 0

        # 총 학습 시간 (분)
        sessions_all = s.query(Session)\
                         .filter(Session.user_id == user_id)\
                         .filter(Session.ended_at.isnot(None)).all()
        total_minutes = 0
        for sess in sessions_all:
            if sess.ended_at and sess.started_at:
                total_minutes += (sess.ended_at - sess.started_at).total_seconds() / 60

        # 전체 평균 집중도
        avg_att = s.query(func.avg(EEGSample.attention))\
                   .join(Session, EEGSample.session_id == Session.session_id)\
                   .filter(Session.user_id == user_id)\
                   .filter(EEGSample.poor_signal < 50).scalar()
        avg_attention = round(float(avg_att or 0), 1)

        # 연속 학습일 계산
        streak = _calc_streak(user_id, s)

        # 오늘 학습 시간
        today = datetime.now().date()
        today_sessions = [sess for sess in sessions_all
                          if sess.started_at and sess.started_at.date() == today]
        today_minutes = sum(
            (sess.ended_at - sess.started_at).total_seconds() / 60
            for sess in today_sessions
            if sess.ended_at and sess.started_at
        )

        # 최근 세션 자가평가
        last_rating = None
        if sessions_all:
            last_sess = max(sessions_all, key=lambda x: x.started_at)
            last_rating = last_sess.self_rating

        # 개인화 모델 존재 여부
        has_model = s.query(UserModel)\
                     .filter_by(user_id=user_id, is_active=True).first() is not None

        return {
            'total_sessions': total_sessions,
            'total_minutes': round(total_minutes, 1),
            'avg_attention': avg_attention,
            'streak_days': streak,
            'today_minutes': round(today_minutes, 1),
            'last_rating': last_rating,
            'has_personalized_model': has_model,
        }
    finally:
        s.close()


def _calc_streak(user_id, s):
    """연속 학습일 계산"""
    today = datetime.now().date()
    streak = 0
    check_date = today
    for _ in range(365):
        has_session = s.query(Session)\
                       .filter(Session.user_id == user_id)\
                       .filter(Session.ended_at.isnot(None))\
                       .filter(func.date(Session.started_at) == check_date).first()
        if has_session:
            streak += 1
            check_date -= timedelta(days=1)
        else:
            break
    return streak


def get_today_timeline(user_id):
    """오늘 집중도 타임라인 (최근 세션 샘플)"""
    s = SessionLocal()
    try:
        today = datetime.now().date()
        # 오늘 가장 최근 세션
        sess = (s.query(Session)
                  .filter(Session.user_id == user_id)
                  .filter(func.date(Session.started_at) == today)
                  .order_by(Session.started_at.desc()).first())
        if not sess:
            return []

        samples = (s.query(EEGSample)
                    .filter(EEGSample.session_id == sess.session_id)
                    .filter(EEGSample.poor_signal < 50)
                    .order_by(EEGSample.timestamp.asc())
                    .limit(60).all())

        return [{
            'timestamp': r.timestamp,
            'attention': r.attention,
            'state': r.rule_label or 'unknown'
        } for r in samples]
    finally:
        s.close()


# ─── 주간/시간대 분석 ──────────────────────────────────────
def get_weekly_analysis(user_id):
    """최근 7일 일별 평균 집중도"""
    s = SessionLocal()
    try:
        result = []
        today = datetime.now().date()
        for i in range(6, -1, -1):
            day = today - timedelta(days=i)
            avg = s.query(func.avg(EEGSample.attention))\
                   .join(Session, EEGSample.session_id == Session.session_id)\
                   .filter(Session.user_id == user_id)\
                   .filter(func.date(Session.started_at) == day)\
                   .filter(EEGSample.poor_signal < 50).scalar()
            result.append({
                'date': str(day),
                'day': ['월','화','수','목','금','토','일'][day.weekday()],
                'avg_attention': round(float(avg or 0), 1)
            })
        return result
    finally:
        s.close()


def get_hourly_pattern(user_id):
    """시간대별 평균 집중도"""
    s = SessionLocal()
    try:
        rows = (s.query(
                    func.hour(func.from_unixtime(EEGSample.timestamp)).label('hour'),
                    func.avg(EEGSample.attention).label('avg_att'),
                    func.count().label('cnt')
                )
                .join(Session, EEGSample.session_id == Session.session_id)
                .filter(Session.user_id == user_id)
                .filter(EEGSample.poor_signal < 50)
                .group_by('hour')
                .order_by('hour').all())
        return [{'hour': r.hour, 'avg_attention': round(float(r.avg_att or 0), 1), 'count': r.cnt}
                for r in rows]
    finally:
        s.close()


# ─── 오답노트 ──────────────────────────────────────────────
def get_wrongnote(user_id):
    s = SessionLocal()
    try:
        rows = (s.query(WrongNote, Material)
                  .outerjoin(Material, WrongNote.material_id == Material.material_id)
                  .filter(WrongNote.user_id == user_id)
                  .filter(WrongNote.is_resolved == False)
                  .order_by(WrongNote.created_at.desc()).all())
        result = []
        for wn, mat in rows:
            d = _to_dict(wn)
            d['material_title'] = mat.title if mat else None
            d['material_category'] = mat.category if mat else None
            d['material_unit'] = mat.unit if mat else None
            result.append(d)
        return result
    finally:
        s.close()


def add_wrongnote(user_id, material_id=None, question_num=None,
                  eeg_state_at_wrong=None, attention_at_wrong=0, note=''):
    s = SessionLocal()
    try:
        wn = WrongNote(
            user_id=user_id,
            material_id=material_id,
            question_num=question_num,
            eeg_state_at_wrong=eeg_state_at_wrong,
            attention_at_wrong=attention_at_wrong,
            note=note,
        )
        s.add(wn); s.commit()
        return wn.wrongnote_id
    finally:
        s.close()


def resolve_wrongnote(wrongnote_id):
    s = SessionLocal()
    try:
        wn = s.query(WrongNote).filter_by(wrongnote_id=wrongnote_id).first()
        if wn:
            wn.is_resolved = True
            s.commit()
    finally:
        s.close()


# ─── 학습 데이터 추출 ──────────────────────────────────────
def get_training_data_with_rating(user_id):
    s = SessionLocal()
    try:
        sessions = (s.query(Session)
                     .filter(Session.user_id == user_id)
                     .filter(Session.self_rating.isnot(None))
                     .order_by(Session.started_at.asc()).all())
        result = []
        for sess in sessions:
            samples = (s.query(EEGSample)
                        .filter(EEGSample.session_id == sess.session_id)
                        .filter(EEGSample.poor_signal < 50)
                        .order_by(EEGSample.timestamp.asc()).all())
            if not samples:
                continue
            result.append({
                'session_id':  sess.session_id,
                'self_rating': sess.self_rating,
                'samples':     [_to_dict(r) for r in samples]
            })
        return result
    finally:
        s.close()


# ─── 유틸 ──────────────────────────────────────────────────
def _to_dict(obj):
    if obj is None: return None
    return {c.name: getattr(obj, c.name) for c in obj.__table__.columns}


if __name__ == '__main__':
    init_db()