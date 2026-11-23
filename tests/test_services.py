"""services.py · api/sessions.py 의 순수 계산 (DB 없이)"""
import pytest
from flask import Flask

from services import downsample, make_score, weighted_wrong
from api.sessions import parse_score
from api.analytics import pearson


@pytest.fixture(autouse=True)
def app_ctx():
    """err() 가 jsonify 를 쓰므로 앱 컨텍스트가 필요하다"""
    app = Flask(__name__)
    with app.app_context():
        yield


def test_make_score_rounding():
    s = make_score(16, 20)
    assert s == {"correct_count": 16, "total_count": 20, "wrong_count": 4, "wrong_rate": 20.0, "accuracy": 80.0}
    assert make_score(None, None) is None
    assert make_score(2, 3)["wrong_rate"] == 33.3


def test_weighted_wrong_is_question_weighted():
    sessions = [{"correct_count": 16, "total_count": 20}, {"correct_count": 6, "total_count": 10}, {"correct_count": None, "total_count": None}]
    assert weighted_wrong(sessions) == 26.7          # (4+4)/30 — 단순 평균이면 30.0
    assert weighted_wrong([]) is None


def test_parse_score_validation():
    ok, e = parse_score({"correct_count": 16, "total_count": 20})
    assert ok == (16, 20) and e is None
    assert parse_score({})[0] == (None, None)
    for body in ({"correct_count": 21, "total_count": 20}, {"correct_count": 5}, {"correct_count": 0, "total_count": 0},
                 {"correct_count": 1.5, "total_count": 20}, {"correct_count": True, "total_count": 20},
                 {"correct_count": "3", "total_count": "501"}, {"correct_count": "a", "total_count": "20"}):
        val, err = parse_score(body)
        assert val is None and err is not None, body
    assert parse_score({"correct_count": "16", "total_count": "20"})[0] == (16, 20)   # 문자열 정수는 허용
    assert parse_score({}, required=True)[1] is not None


def sample(ts, att, poor=0, rule="focus", ml=None):
    return {"ts": ts, "attention": att, "meditation": 50, "poor_signal": poor, "rule_label": rule, "ml_label": ml}


def test_downsample_keeps_all_when_small_and_buckets_when_large():
    raw = [sample(100 + i, 50 + i) for i in range(5)]
    items, down = downsample(raw, 10, 100)
    assert not down and [x["t"] for x in items] == [0, 1, 2, 3, 4]
    raw = [sample(100 + i, 60 if i % 2 else 30, rule="focus" if i % 2 else "drowsy") for i in range(100)]
    items, down = downsample(raw, 10, 100)
    assert down and len(items) == 10
    assert all(0 <= x["t"] < 100 for x in items)
    assert all(x["state"] in ("focus", "drowsy") for x in items)


def test_downsample_unknown_when_invalid():
    raw = [sample(0, 0, poor=200)] + [sample(1 + i, 70) for i in range(3)]
    items, _ = downsample(raw, 10, 0)
    assert items[0]["state"] == "unknown" and items[0]["poor_signal"] == 200
    assert items[1]["state"] == "focus"
    # ml_label 이 있으면 그것이 상태
    items, _ = downsample([sample(0, 70, rule="focus", ml="drowsy")], 10, 0)
    assert items[0]["state"] == "drowsy"


def test_pearson():
    assert pearson([1, 2], [1, 2]) is None                       # 3개 미만
    r = pearson([10, 20, 30, 40], [40, 30, 20, 10])
    assert r["r"] == -1.0 and r["n"] == 4 and r["slope"] == -1.0 and r["intercept"] == 50.0
    assert pearson([1, 1, 1], [1, 2, 3]) is None                 # 분산 0
