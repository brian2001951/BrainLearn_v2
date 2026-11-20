"""ThinkGear Connector(TGC) 리더 스레드.

예전 백엔드(legacy_v1/app.py eeg_reader)에서 헤드셋 연결이 확인된 방식 그대로:
TCP 13854 접속 → {"enableRawOutput": false, "format": "Json"} 전송 → '\\r' 로 구분된 JSON 줄 파싱.
끊기면 5초 후 재연결하고, 그동안 connected: false 프레임을 보낸다.
"""
import json
import socket
import time

TGC_INIT = b'{"enableRawOutput": false, "format": "Json"}'


def run(pipeline, host, port, retry_sec=5):
    logged_fail = False
    while True:
        sock = None
        try:
            sock = socket.create_connection((host, port), timeout=10)
            sock.sendall(TGC_INIT)
            sock.settimeout(15)   # 15초 동안 아무 데이터도 없으면 다시 연결
            print(f"[EEG] ThinkGear Connector 연결 성공 ({host}:{port})")
            logged_fail = False
            buffer = ""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                buffer += chunk.decode("utf-8", errors="ignore")
                # TGC 는 '\r' 로 구분하지만 버전에 따라 '\r\n' 도 있어 둘 다 받는다
                lines = buffer.replace("\r\n", "\r").replace("\n", "\r").split("\r")
                buffer = lines[-1]
                if len(buffer) > 65536:    # 구분자 없이 쌓이기만 하면 버린다 (잘못된 포맷 방어)
                    buffer = ""
                for line in lines[:-1]:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(data, dict):
                        pipeline.on_packet(data)
        except (OSError, socket.timeout) as e:
            if not logged_fail:
                print(f"[EEG] ThinkGear Connector 연결 실패 ({host}:{port}): {e} — {retry_sec}초마다 재시도")
                logged_fail = True
        finally:
            if sock:
                try:
                    sock.close()
                except OSError:
                    pass
        pipeline.set_disconnected()
        time.sleep(retry_sec)
