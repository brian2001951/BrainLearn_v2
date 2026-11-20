"""EEG 브리지 — 학생 PC 에서 실행. ThinkGear Connector 의 뇌파를 (클라우드) 서버로 밀어 넣는다 (API_CONTRACT §12).

    MindWave2 ─BT→ ThinkGear Connector(이 PC, 13854) ─TCP→ 이 스크립트 ─Socket.IO eeg_push→ 서버 ─eeg_data→ 브라우저

준비
    pip install "python-socketio[client]" websocket-client
    서버의 설정 페이지 → "다른 컴퓨터에서 헤드셋 연결" → 토큰 발급

실행
    python eeg/bridge_client.py --server https://brainlearn.example.com --token bl_xxxxx
    python eeg/bridge_client.py --server http://localhost:5000 --token bl_xxxxx --tgc-port 13855   # 가짜 TGC 로 시험

- TGC 와 서버 어느 쪽이 끊겨도 5초마다 다시 연결한다.
- 토큰은 명령줄 대신 환경변수 BL_TOKEN 으로 줘도 된다.
"""
import argparse
import json
import os
import socket
import sys
import threading
import time

try:
    import socketio
except ImportError:  # pragma: no cover
    sys.exit('python-socketio 가 필요합니다:  pip install "python-socketio[client]" websocket-client')

TGC_INIT = b'{"enableRawOutput": false, "format": "Json"}'
FORWARD_KEYS = ("poorSignalLevel", "eSense", "eegPower", "status", "blinkStrength")


class Bridge:
    def __init__(self, server, token, tgc_host, tgc_port, retry=5):
        self.server, self.token, self.tgc_host, self.tgc_port, self.retry = server.rstrip("/"), token, tgc_host, tgc_port, retry
        self.sio = socketio.Client(reconnection=True, reconnection_delay=retry, reconnection_delay_max=retry * 2,
                                   logger=False, engineio_logger=False)
        self.sent = 0
        self.stop = False
        self.ready = threading.Event()
        self.sio.on("connect", self._on_connect)
        self.sio.on("disconnect", self._on_disconnect)
        self.sio.on("bridge_ack", lambda d: print(f"[bridge] 서버 인증 완료 (user_id {d.get('user_id')})"))
        self.sio.on("connect_error", lambda e: print(f"[bridge] 서버 연결 실패: {e} — 토큰과 서버 주소를 확인하세요"))

    # ─── 서버 쪽 ─────────────────────────────────────────────
    def _on_connect(self):
        self.ready.set()
        print(f"[bridge] 서버 연결됨: {self.server}")

    def _on_disconnect(self, reason=None):
        self.ready.clear()
        server_side = reason is not None and str(reason) == str(getattr(self.sio, "reason", None) and self.sio.reason.SERVER_DISCONNECT)
        if server_side:
            # 서버가 끊은 경우(토큰 무효화·재발급): 자동 재접속이 되지 않으므로 안내하고 종료한다
            print("[bridge] 서버가 연결을 끊었어요 — 토큰이 무효화됐거나 다시 발급됐어요. 설정 페이지에서 새 토큰을 받아 다시 실행하세요.")
            self.stop = True
        else:
            print("[bridge] 서버 연결 끊김 — 다시 연결합니다")

    def connect_server(self):
        while True:
            try:
                self.sio.connect(self.server, auth={"token": self.token}, transports=["websocket", "polling"],
                                 wait_timeout=10)
                return
            except Exception as e:
                print(f"[bridge] 서버 연결 실패: {e} — {self.retry}초 뒤 재시도")
                time.sleep(self.retry)

    def push(self, packet):
        if not self.ready.is_set():
            return
        data = {k: packet[k] for k in FORWARD_KEYS if k in packet}
        if not data:
            return
        try:
            self.sio.emit("eeg_push", data)
            self.sent += 1
            if self.sent % 60 == 1:
                print(f"[bridge] 전송 중… ({self.sent}개) poorSignal={data.get('poorSignalLevel', '-')}"
                      f" attention={(data.get('eSense') or {}).get('attention', '-')}")
        except Exception as e:
            print(f"[bridge] 전송 실패: {e}")

    # ─── TGC 쪽 ──────────────────────────────────────────────
    def read_tgc_forever(self):
        logged = False
        while not self.stop:
            sock = None
            try:
                sock = socket.create_connection((self.tgc_host, self.tgc_port), timeout=10)
                sock.sendall(TGC_INIT)
                sock.settimeout(15)
                print(f"[bridge] ThinkGear Connector 연결 성공 ({self.tgc_host}:{self.tgc_port})")
                logged = False
                buf = ""
                while True:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    buf += chunk.decode("utf-8", errors="ignore")
                    lines = buf.replace("\r\n", "\r").replace("\n", "\r").split("\r")
                    buf = lines[-1]
                    for line in lines[:-1]:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            data = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(data, dict):
                            self.push(data)
                    if self.stop:
                        break
            except (OSError, socket.timeout) as e:
                if not logged:
                    print(f"[bridge] ThinkGear Connector 연결 실패 ({self.tgc_host}:{self.tgc_port}): {e} — "
                          f"{self.retry}초마다 재시도 (TGC 가 켜져 있고 헤드셋이 연결됐는지 확인)")
                    logged = True
            finally:
                if sock:
                    try:
                        sock.close()
                    except OSError:
                        pass
            if self.stop:
                break
            self.push({"status": "notfound"})   # 서버 화면에 '미착용'으로 표시
            time.sleep(self.retry)


def main():
    if hasattr(sys.stdout, "reconfigure"):   # Windows 콘솔에서 한글 출력이 깨지지 않게
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="BrainLearn EEG 브리지 (학생 PC → 서버)")
    ap.add_argument("--server", required=True, help="서버 주소 예) https://brainlearn.example.com")
    ap.add_argument("--token", default=os.environ.get("BL_TOKEN"), help="설정 페이지에서 발급한 기기 토큰 (또는 환경변수 BL_TOKEN)")
    ap.add_argument("--tgc-host", default="127.0.0.1")
    ap.add_argument("--tgc-port", type=int, default=13854)
    args = ap.parse_args()
    if not args.token:
        sys.exit("토큰이 필요합니다: --token bl_xxxx (설정 → 다른 컴퓨터에서 헤드셋 연결 → 토큰 발급)")
    b = Bridge(args.server, args.token, args.tgc_host, args.tgc_port)
    b.connect_server()
    try:
        b.read_tgc_forever()
    except KeyboardInterrupt:
        print("\n[bridge] 종료")
    finally:
        try:
            b.sio.disconnect()
        except Exception:
            pass


if __name__ == "__main__":
    main()
