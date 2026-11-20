"""가짜 ThinkGear Connector — 헤드셋 없이 '헤드셋 모드(EEG_SOURCE=tgc)' 경로를 시험한다.

ThinkGear Connector 와 똑같이 TCP 13854 에서 기다리다가, 클라이언트가 붙으면
'\\r' 로 구분된 JSON 패킷을 1초마다 보낸다 (eSense · eegPower · poorSignalLevel, 가끔 blinkStrength).

    python backend_handoff/tools/fake_tgc.py                 # focus → relax → drowsy 를 돌아가며
    python backend_handoff/tools/fake_tgc.py --state drowsy  # 한 상태 고정
    python backend_handoff/tools/fake_tgc.py --off-after 30  # 30초 뒤 헤드셋 전원 꺼짐 흉내 ({"status":"notfound"})
    python backend_handoff/tools/fake_tgc.py --drop-after 40 # 40초 뒤 연결을 끊어 재연결 확인

다른 창에서 run_backend.bat (헤드셋 모드) 를 켜면 서버 창에 "ThinkGear Connector 연결 성공" 이 떠야 한다.
실제 ThinkGear Connector 가 켜져 있으면 포트가 겹치니 먼저 끈다.
"""
import argparse
import json
import math
import random
import socket
import sys
import threading
import time

STATES = ("focus", "relax", "drowsy")
ATT = {"focus": 76, "relax": 53, "drowsy": 29}
MED = {"focus": 48, "relax": 64, "drowsy": 57}
BASE = {"delta": 180000, "theta": 52000, "lowAlpha": 16000, "highAlpha": 12000,
        "lowBeta": 11000, "highBeta": 9000, "lowGamma": 4200, "highGamma": 2100}
MULT = {"focus": {"theta": 0.75, "delta": 0.8, "lowBeta": 1.3, "highBeta": 1.45, "lowGamma": 1.2},
        "relax": {"lowAlpha": 1.4, "highAlpha": 1.35, "highBeta": 0.95},
        "drowsy": {"theta": 1.5, "delta": 1.6, "lowAlpha": 1.15, "highBeta": 0.65, "lowBeta": 0.75}}


def packets(state_fn, off_after=None):
    rng = random.Random()
    att = med = 50.0
    t0 = time.time()
    while True:
        elapsed = time.time() - t0
        if off_after and elapsed > off_after:
            yield {"status": "notfound"}
            continue
        st = state_fn(elapsed)
        att += (ATT[st] - att) * 0.12 + rng.gauss(0, 6)
        med += (MED[st] - med) * 0.1 + rng.gauss(0, 5)
        att, med = max(1, min(100, att)), max(1, min(100, med))
        poor = 0 if rng.random() > 0.04 else rng.choice([26, 51])
        power = {k: int(v * MULT[st].get(k, 1.0) * math.exp(rng.gauss(0, 0.35))) for k, v in BASE.items()}
        yield {"poorSignalLevel": poor, "eSense": {"attention": int(round(att)), "meditation": int(round(med))},
               "eegPower": power}
        if rng.random() < 0.15:
            yield {"blinkStrength": rng.randint(20, 120)}


def serve(conn, addr, args):
    print(f"[fake-tgc] 클라이언트 연결: {addr}")
    conn.settimeout(2)
    try:
        conn.recv(1024)   # {"enableRawOutput": false, "format": "Json"}
    except (OSError, socket.timeout):
        pass
    if args.state:
        state_fn = lambda e: args.state
    else:
        state_fn = lambda e: STATES[int(e // 40) % 3]
    t0 = time.time()
    try:
        for i, p in enumerate(packets(state_fn, args.off_after)):
            if args.drop_after and time.time() - t0 > args.drop_after:
                print("[fake-tgc] 연결을 일부러 끊습니다 (재연결 확인용)")
                break
            data = (json.dumps(p) + "\r").encode()
            if i % 7 == 3:       # 패킷이 둘로 쪼개져 와도 파싱되는지 확인
                conn.sendall(data[: len(data) // 2])
                time.sleep(0.05)
                conn.sendall(data[len(data) // 2:])
            else:
                conn.sendall(data)
            if "poorSignalLevel" in p or "status" in p:
                time.sleep(1.0)
    except OSError as e:
        print(f"[fake-tgc] 연결 종료: {e}")
    finally:
        conn.close()


def main():
    if hasattr(sys.stdout, "reconfigure"):   # Windows 콘솔에서 한글 출력이 깨지지 않게
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="가짜 ThinkGear Connector")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=13854)
    ap.add_argument("--state", choices=STATES, help="상태 고정 (기본: 40초마다 순환)")
    ap.add_argument("--off-after", type=float, help="n초 뒤 헤드셋 전원 꺼짐 흉내")
    ap.add_argument("--drop-after", type=float, help="n초 뒤 TCP 연결 끊기 (서버가 5초 뒤 재연결해야 함)")
    args = ap.parse_args()
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        srv.bind((args.host, args.port))
    except OSError as e:
        sys.exit(f"[fake-tgc] {args.host}:{args.port} 에 바인딩 실패: {e} — 실제 ThinkGear Connector 가 켜져 있으면 먼저 끄세요")
    srv.listen(5)
    print(f"[fake-tgc] {args.host}:{args.port} 에서 대기 중 (Ctrl+C 로 종료)")
    try:
        while True:
            conn, addr = srv.accept()
            threading.Thread(target=serve, args=(conn, addr, args), daemon=True).start()
    except KeyboardInterrupt:
        print("\n[fake-tgc] 종료")


if __name__ == "__main__":
    main()
