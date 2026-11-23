"""뇌파 검증용 블록 측정 (과제 유도 라벨).

자가평가(세션당 라벨 1개) 대신, 정해진 과제로 상태를 '만들어서' 구간마다 라벨을 자동으로 붙인다.
EEG 연구에서 쓰는 블록 설계(block design)다.

  눈 감고 휴식 (eyes_closed)  → 이완   : 눈을 감으면 알파파가 커지는 현상(가장 재현성 높은 EEG 반응)
  암산         (arithmetic)   → 집중   : 1000 에서 7 씩 빼기 같은 연속 암산 (눈 뜨고)
  눈 뜨고 휴식 (eyes_open)    → 이완   : 화면의 + 표시만 바라보기. '눈 뜨고 감은 것'만 구분한 게 아님을 보이는 대조군

한 라운드 = 3블록(순서는 라운드마다 섞음). 기본 6라운드 × 3블록 × 50초 + 준비시간 ≈ 18분.
라운드 수가 통계 검정력을 정한다: 집중 vs 휴식 비교는 가능한 라벨 배치가 2^라운드 가지이고 집중/휴식을 통째로 맞바꾼
배치는 정확도가 같아서, 5라운드면 최소 p = 2/32 = 0.0625 로 p<0.05 가 원리적으로 불가능하다 → 6라운드 이상.
헤드셋만 있으면 되고 웹 서버·DB 와 무관하다 (ThinkGear Connector 에 직접 붙는다).

    python calibrate.py --name min                  # 기본 (6라운드, 블록 50초, 약 18분)
    python calibrate.py --name min --rounds 8 --block 50
    python calibrate.py --name test --port 13854 --block 20 --rounds 1   # 빠른 동작 확인 (fake_tgc 로도 가능)

결과: calibration_data/<name>_<날짜시각>.csv  →  python -m ml.block_eval calibration_data/<파일>.csv
"""
import argparse
import csv
import json
import os
import random
import socket
import sys
import threading
import time
from datetime import datetime

TGC_INIT = b'{"enableRawOutput": false, "format": "Json"}'
BAND_KEYS = ("delta", "theta", "lowAlpha", "highAlpha", "lowBeta", "highBeta", "lowGamma", "highGamma")
BAND_COLS = ("delta", "theta", "low_alpha", "high_alpha", "low_beta", "high_beta", "low_gamma", "high_gamma")

CONDITIONS = {
    "eyes_closed": {"label": "relax", "ko": "눈 감고 휴식",
                    "guide": "편하게 앉아 눈을 감고 쉬세요. 아무 생각도 하지 않아도 됩니다.\n  끝나면 '삐-삐-삐' 소리가 납니다."},
    "arithmetic": {"label": "focus", "ko": "암산",
                   "guide": "눈을 뜨고, 머릿속으로 {start} 에서 7 씩 계속 빼세요. ({start} → {n1} → {n2} → ...)\n"
                            "  틀려도 괜찮으니 멈추지 말고 최대한 빠르게 계속하세요. 소리 내지 마세요."},
    "eyes_open": {"label": "relax", "ko": "눈 뜨고 휴식",
                  "guide": "눈을 뜨고 화면 가운데 '+' 만 편하게 바라보세요. 생각은 비우세요."},
}
FIELDS = ["ts", "person", "round", "block", "condition", "label", "phase",
          "attention", "meditation", "poor_signal", *BAND_COLS]


def beep(kind="start"):
    try:
        import winsound
        if kind == "start":
            winsound.Beep(880, 250)
        else:
            for _ in range(3):
                winsound.Beep(660, 180)
                time.sleep(0.08)
    except Exception:
        sys.stdout.write("\a")
        sys.stdout.flush()


class Reader(threading.Thread):
    """TGC 에서 1Hz 패킷(poorSignalLevel 포함)을 받아 최신 값을 보관하고, 콜백으로 넘긴다"""

    def __init__(self, host, port, on_sample):
        super().__init__(daemon=True)
        self.host, self.port, self.on_sample = host, port, on_sample
        self.att = self.med = 0
        self.power = {k: 0 for k in BAND_KEYS}
        self.poor = 200
        self.connected = False
        self.error = None

    def run(self):
        while True:
            try:
                sock = socket.create_connection((self.host, self.port), timeout=10)
                sock.sendall(TGC_INIT)
                sock.settimeout(15)
                self.connected, self.error = True, None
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
                            d = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(d, dict):
                            self._apply(d)
            except OSError as e:
                self.error = str(e)
            self.connected = False
            self.poor = 200
            time.sleep(2)

    def _apply(self, d):
        if isinstance(d.get("eSense"), dict):
            self.att = int(d["eSense"].get("attention", 0) or 0)
            self.med = int(d["eSense"].get("meditation", 0) or 0)
        if isinstance(d.get("eegPower"), dict):
            self.power = {k: int(d["eegPower"].get(k, 0) or 0) for k in BAND_KEYS}
        if "poorSignalLevel" in d:
            self.poor = int(d["poorSignalLevel"])
        elif str(d.get("status", "")).lower() in ("scanning", "notfound", "idle"):
            self.poor = 200
        else:
            return
        if self.poor >= 200:
            self.att = self.med = 0
            self.power = {k: 0 for k in BAND_KEYS}
        self.on_sample({"ts": time.time(), "attention": self.att, "meditation": self.med, "poor_signal": self.poor,
                        **{c: self.power[k] for c, k in zip(BAND_COLS, BAND_KEYS)}})


class Recorder:
    def __init__(self, path, person):
        self.person = person
        self.f = open(path, "w", newline="", encoding="utf-8")
        self.w = csv.DictWriter(self.f, fieldnames=FIELDS)
        self.w.writeheader()
        self.lock = threading.Lock()
        self.ctx = {"round": 0, "block": -1, "condition": "", "label": "", "phase": "setup"}
        self.n = 0
        self.last = None

    def set(self, **kw):
        with self.lock:
            self.ctx.update(kw)

    def on_sample(self, s):
        with self.lock:
            self.last = s
            if self.ctx["phase"] == "setup":
                return
            self.w.writerow({**s, "ts": f"{s['ts']:.3f}", "person": self.person, **self.ctx})
            self.f.flush()
            self.n += 1

    def close(self):
        self.f.close()


def status_line(rd, rec, remain, title):
    poor = rd.poor
    sig = "좋음" if poor == 0 else "보통" if poor < 50 else "나쁨/미착용"
    sys.stdout.write(f"\r  [{title}] 남은 {remain:3d}초 | 신호 {sig:<6} (poor {poor:3d}) | 집중 {rd.att:3d} 안정 {rd.med:3d}   ")
    sys.stdout.flush()


def wait_signal(rd, need=5, timeout=180):
    print("\n[1/3] 신호 확인 — 헤드셋을 쓰고 이마 센서·귀 클립을 밀착하세요. 'poor 0' 이 5초 연속이면 시작합니다.")
    ok, t0 = 0, time.time()
    while time.time() - t0 < timeout:
        if not rd.connected:
            sys.stdout.write(f"\r  ThinkGear Connector 연결 대기 중... {rd.error or ''}"[:110].ljust(110))
            sys.stdout.flush()
            ok = 0
        else:
            ok = ok + 1 if rd.poor == 0 else 0
            status_line(rd, None, max(0, need - ok), "신호 확인")
            if ok >= need:
                print("\n  신호 양호.")
                return True
        time.sleep(1)
    print("\n  신호가 계속 불안정합니다. 그래도 진행하려면 Enter, 그만두려면 Ctrl+C")
    input()
    return True


def run_block(rd, rec, rnd, idx, cond, block_sec, prep_sec):
    info = CONDITIONS[cond]
    start = random.randint(700, 1500)
    guide = info["guide"].format(start=start, n1=start - 7, n2=start - 14)
    print(f"\n\n━━ 라운드 {rnd} · 블록 {idx + 1}: {info['ko']} ({block_sec}초) ━━")
    print("  " + guide)
    if cond == "eyes_open":
        print("\n" + " " * 30 + "+\n")
    # 준비 구간 (기록은 하되 phase=prep 으로 남겨 평가에서 뺀다)
    rec.set(round=rnd, block=idx, condition=cond, label=info["label"], phase="prep")
    for r in range(prep_sec, 0, -1):
        status_line(rd, rec, r, "준비")
        time.sleep(1)
    beep("start")
    rec.set(phase="task")
    t_end = time.time() + block_sec
    while True:
        remain = int(round(t_end - time.time()))
        if remain <= 0:
            break
        status_line(rd, rec, remain, info["ko"])
        time.sleep(min(1.0, max(0.05, t_end - time.time())))
    rec.set(phase="rest")
    beep("end")


def main():
    ap = argparse.ArgumentParser(description="BrainLearn 뇌파 검증용 블록 측정")
    ap.add_argument("--name", required=True, help="측정 대상 이름(영문/숫자). 파일명과 사람 구분에 쓰임")
    ap.add_argument("--rounds", type=int, default=6, help="라운드 수, 기본 6 (5 이하면 집중 vs 휴식의 p<0.05 가 원리적으로 불가능)")
    ap.add_argument("--block", type=int, default=50, help="블록 길이(초), 기본 50")
    ap.add_argument("--prep", type=int, default=8, help="블록 사이 준비 시간(초)")
    ap.add_argument("--host", default=os.environ.get("TGC_HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("TGC_PORT", "13854")))
    ap.add_argument("--seed", type=int, default=None)
    args = ap.parse_args()

    os.makedirs("calibration_data", exist_ok=True)
    path = os.path.join("calibration_data", f"{args.name}_{datetime.now():%Y%m%d_%H%M}.csv")
    rec = Recorder(path, args.name)
    rd = Reader(args.host, args.port, rec.on_sample)
    rd.start()

    rng = random.Random(args.seed)
    conds = list(CONDITIONS)
    plan = []
    for r in range(args.rounds):
        order = conds[:]
        rng.shuffle(order)
        if plan and order[0] == plan[-1]:      # 같은 조건이 라운드 경계에서 연달아 오지 않게
            order[0], order[-1] = order[-1], order[0]
        plan += order
    total = len(plan) * (args.block + args.prep)
    print("=" * 70)
    print(f" BrainLearn 뇌파 블록 측정 — {args.name}")
    print(f" {args.rounds}라운드 × 3블록 × {args.block}초  (총 약 {total // 60}분 {total % 60}초)")
    print(" 측정 중에는 말하기·고개 움직이기·이 악물기를 피하세요 (근육 잡음이 뇌파보다 큽니다).")
    print(f" 저장: {path}")
    print("=" * 70)
    try:
        wait_signal(rd)
        input("\n[2/3] 준비되면 Enter 를 누르세요. ")
        print("[3/3] 측정 시작")
        for i, cond in enumerate(plan):
            run_block(rd, rec, i // 3 + 1, i, cond, args.block, args.prep)
        print(f"\n\n측정 완료 — 샘플 {rec.n}개 저장: {path}")
        print(f"평가:  python -m ml.block_eval {path}")
    except KeyboardInterrupt:
        print(f"\n\n중단됨 — 지금까지 샘플 {rec.n}개 저장: {path}")
    finally:
        rec.close()


if __name__ == "__main__":
    main()
