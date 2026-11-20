"""MySQL 접근. SQLAlchemy Core + 직접 쓴 SQL (테이블 구조는 backend_handoff/schema.sql 과 동일).

- 요청마다 커넥션 풀에서 꺼내 쓰고 바로 반납한다 (스레드 안전, EEG 스레드도 같은 함수 사용).
- 시간은 MySQL의 CURRENT_TIMESTAMP 대신 파이썬 로컬 시각(KST)을 직접 넣는다.
"""
import json
from contextlib import contextmanager

from sqlalchemy import bindparam, create_engine, text

import config

engine = None


def init_engine(url=None):
    global engine
    engine = create_engine(url or config.DB_URL, pool_pre_ping=True, pool_recycle=1800,
                           pool_size=10, max_overflow=20, future=True)
    return engine


def _stmt(sql, params):
    st = text(sql)
    expanding = [k for k, v in params.items() if isinstance(v, (list, tuple, set))]
    if expanding:
        st = st.bindparams(*[bindparam(k, expanding=True) for k in expanding])
        for k in expanding:
            params[k] = list(params[k])
    return st


def rows(sql, conn=None, **params):
    st = _stmt(sql, params)
    if conn is not None:
        return [dict(r._mapping) for r in conn.execute(st, params)]
    with engine.connect() as c:
        return [dict(r._mapping) for r in c.execute(st, params)]


def row(sql, conn=None, **params):
    r = rows(sql, conn=conn, **params)
    return r[0] if r else None


def scalar(sql, conn=None, **params):
    r = row(sql, conn=conn, **params)
    return next(iter(r.values())) if r else None


def execute(sql, conn=None, **params):
    """INSERT/UPDATE/DELETE. (rowcount, lastrowid) 반환"""
    st = _stmt(sql, params)
    if conn is not None:
        res = conn.execute(st, params)
        return res.rowcount, getattr(res, "lastrowid", None)
    with engine.begin() as c:
        res = c.execute(st, params)
        return res.rowcount, getattr(res, "lastrowid", None)


def executemany(sql, seq, conn=None):
    if not seq:
        return
    if conn is not None:
        conn.execute(text(sql), seq)
        return
    with engine.begin() as c:
        c.execute(text(sql), seq)


@contextmanager
def tx():
    """트랜잭션 블록: with db.tx() as c: db.execute(..., conn=c)"""
    with engine.begin() as c:
        yield c


# ─── 스키마 보정 ─────────────────────────────────────────────────────
# schema.sql 이 바뀐 뒤 예전 DB 로 서버를 켜도 동작하도록, 빠진 컬럼만 조용히 추가한다.
# (팀원 PC 마다 DB 가 따로 있으므로 "ALTER 를 직접 실행하세요"보다 안전하다)
SCHEMA_PATCHES = [
    # (table, column, ALTER 문)
    ("user_models", "metrics",
     "ALTER TABLE user_models ADD COLUMN metrics JSON NULL COMMENT '교차검증 상세(세션/윈도우 정확도, 기준선, 혼동행렬)'"),
]


def column_exists(table, column):
    return bool(scalar("SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = DATABASE() "
                       "AND table_name = :t AND column_name = :c", t=table, c=column))


def ensure_schema():
    """빠진 컬럼을 추가한다. 추가한 (table, column) 목록을 돌려준다."""
    added = []
    for table, column, ddl in SCHEMA_PATCHES:
        if not column_exists(table, column):
            execute(ddl)
            added.append((table, column))
    return added


def jload(v, default=None):
    if v is None:
        return default
    if isinstance(v, (list, dict)):
        return v
    try:
        return json.loads(v)
    except (TypeError, ValueError):
        return default
