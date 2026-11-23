"""eeg/reader.py · eeg/pipeline.py — 가짜 ThinkGear Connector 로 수신 경로를 검증한다 (DB 없이)"""
import json
import socket
import threading
import time


from eeg import reader
from eeg.pipeline import Pipeline, rule_state


class StubPipeline:
    def __init__(self):
        self.packets, self.disconnects = [], 0
        self.got = threading.Event()

    def on_packet(self, data):
        self.packets.append(data)
        if len(self.packets) >= 4:
            self.got.set()

    def set_disconnected(self, *_):
        self.disconnects += 1


def fake_tgc(port, script, ready):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", port))
    srv.listen(1)
    ready.set()
    conn, _ = srv.accept()
    init = conn.recv(1024)
    assert b"format" in init and b"Json" in init          # 서버가 JSON 포맷을 요청해야 한다
    for chunk in script:
        conn.sendall(chunk)
        time.sleep(0.05)
    conn.close()
    srv.close()


def test_reader_parses_split_packets_and_ignores_garbage():
    pkt = lambda d: (json.dumps(d) + "\r").encode()
    p1 = pkt({"poorSignalLevel": 0, "eSense": {"attention": 70, "meditation": 50}, "eegPower": {"delta": 1}})
    script = [p1[:20], p1[20:],                                   # 둘로 쪼개진 패킷
              pkt({"blinkStrength": 55}),                         # 비주기 패킷
              b"not json at all\r",                               # 깨진 줄
              pkt({"status": "scanning"}),
              (json.dumps({"poorSignalLevel": 200}) + "\r\n").encode()]   # \r\n 구분
    port, ready = 13999, threading.Event()
    threading.Thread(target=fake_tgc, args=(port, script, ready), daemon=True).start()
    ready.wait(2)
    stub = StubPipeline()
    t = threading.Thread(target=reader.run, args=(stub, "127.0.0.1", port, 0.2), daemon=True)
    t.start()
    assert stub.got.wait(5), f"패킷 4개를 받아야 하는데 {len(stub.packets)}개"
    kinds = [next(iter(p)) for p in stub.packets]
    assert kinds == ["poorSignalLevel", "blinkStrength", "status", "poorSignalLevel"]
    assert stub.packets[0]["eSense"]["attention"] == 70
    time.sleep(0.6)
    assert stub.disconnects >= 1           # 서버가 끊으면 set_disconnected 후 재연결 시도


def test_rule_state_thresholds():
    assert rule_state(80, 0) == "focus" and rule_state(50, 0) == "relax" and rule_state(20, 0) == "drowsy"
    assert rule_state(60, 30) == "focus"       # 신호 약하면 기준 완화
    assert rule_state(0, 0) == "unknown" and rule_state(70, 50) == "unknown" and rule_state(70, 200) == "unknown"


def test_stabilize_needs_five_frames_and_changes_message_once():
    p = Pipeline("simulator")
    states = [p._stabilize(1, "focus")[0] for _ in range(5)]
    assert states == ["focus"] * 5             # 아직 확정 상태가 없을 때는 후보를 바로 보여주고, 5프레임째 확정
    for _ in range(4):
        st, _ = p._stabilize(1, "drowsy")
    assert st == "focus"                       # 확정된 뒤에는 4프레임까지 유지
    st, msg = p._stabilize(1, "drowsy")
    assert st == "drowsy"                      # 5프레임째 전환
    st2, msg2 = p._stabilize(1, "drowsy")
    assert msg2 == msg                         # 같은 상태면 메시지 유지
    # 다른 사용자는 따로 안정화된다
    assert p._stabilize(2, "relax")[0] == "relax"


def test_on_packet_status_means_headset_off(monkeypatch):
    p = Pipeline("simulator")
    ticks = []
    monkeypatch.setattr(p, "_tick", lambda ch: ticks.append((ch.poor, ch.att)))
    p.on_packet({"poorSignalLevel": 0, "eSense": {"attention": 66, "meditation": 40}, "eegPower": {"theta": 10}})
    p.on_packet({"blinkStrength": 30})                       # tick 없음
    p.on_packet({"status": "notfound"})                      # 미착용으로 tick
    assert ticks == [(0, 66), (200, 0)]
    assert p.power["theta"] == 0


def test_bridge_channels_are_per_user(monkeypatch):
    p = Pipeline("none")
    ticks = []
    monkeypatch.setattr(p, "_tick", lambda ch: ticks.append((ch.uid, ch.att)))
    p.bridge_connect(7)
    p.bridge_packet(7, {"poorSignalLevel": 0, "eSense": {"attention": 55, "meditation": 50}})
    p.bridge_packet(8, {"poorSignalLevel": 0, "eSense": {"attention": 20, "meditation": 50}})   # 연결(bridge_connect) 없는 패킷은 무시
    p.on_packet({"poorSignalLevel": 0, "eSense": {"attention": 90, "meditation": 50}})          # 로컬 채널
    assert ticks == [(7, 55), (None, 90)]
    assert p.bridge_connected(7) and not p.bridge_connected(8) and p.local.connected
    assert p.local.att == 90 and p.bridges[7].att == 55                                        # 신호가 섞이지 않는다
    p.bridge_disconnect(7)
    assert 7 in p.bridges and not p.bridge_connected(7)                                        # 끊겨도 브리지 사용자로 남는다
    p.bridge_forget(7)
    assert 7 not in p.bridges


def test_rule_state_personal_thresholds():
    th = {"focus": 48, "drowsy": 20}
    assert rule_state(50, 0, th) == "focus" and rule_state(30, 0, th) == "relax" and rule_state(15, 0, th) == "drowsy"
    assert rule_state(40, 30, th) == "focus"   # 신호 약하면 개인 기준도 10 완화
    assert rule_state(50, 0, None) == "relax"  # 개인 값이 없으면 고정 임계값(65/40)
