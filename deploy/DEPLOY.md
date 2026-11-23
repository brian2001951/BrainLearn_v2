# AWS 배포 (EC2 한 대 + Route 53 도메인 + HTTPS)

구성: **EC2(Ubuntu 24.04) 한 대**에 MySQL · BrainLearn(systemd) · Caddy(HTTPS 인증서 자동 발급·갱신)를 모두 올린다.
헤드셋은 서버가 아니라 **시연 PC**에 붙어 있으므로, 시연 PC에서 `run_bridge.bat` 이 뇌파를 서버로 보낸다.

```
MindWave2 ─BT→ ThinkGear Connector(시연 PC) → run_bridge.bat ─HTTPS/웹소켓→ www.도메인 (Caddy → 앱 :5000 → MySQL)
                                                                              ↑ 브라우저도 같은 주소로 접속
```

예상 비용(대략, 서울 리전): EC2 t3.small 월 약 $19 + 고정 IP 월 약 $3.6 + 도메인 연 $14~15(.com) + 호스팅 영역 월 $0.5.

---

## 1. 도메인 구매 (Route 53) — 먼저 시작 (등록에 수 분~수십 분)

1. AWS 콘솔 → **Route 53 → 도메인 등록(Register domains)** → 원하는 이름 검색 → 구매
   - 연락처 정보 입력, **자동 갱신은 끄기**(한 달만 쓸 거라면)
2. 등록이 끝나면 **호스팅 영역(Hosted zones)** 에 같은 이름의 영역이 자동으로 생긴다.

## 2. EC2 생성

1. 리전: **서울(ap-northeast-2)**
2. EC2 → 인스턴스 시작
   - AMI: **Ubuntu Server 24.04 LTS**
   - 인스턴스 유형: **t3.small** (2GB. t3.micro 는 lightgbm 설치·학습 중 메모리가 빠듯함)
   - 키 페어: 새로 만들기 → `.pem` 저장
   - 스토리지: **20GB gp3**
   - 보안 그룹 인바운드:
     | 포트 | 소스 | 용도 |
     |---|---|---|
     | 22 (SSH) | **내 IP** | 접속 |
     | 80 (HTTP) | 0.0.0.0/0 | 인증서 발급 · https 리다이렉트 |
     | 443 (HTTPS) | 0.0.0.0/0 | 서비스 |
     - **5000·3306 은 열지 않는다** (앱·DB는 서버 안에서만 접근)
3. **탄력적 IP(Elastic IP)** 할당 → 이 인스턴스에 연결 (재부팅해도 IP 고정)

## 3. DNS 연결 (Route 53 → 호스팅 영역 → 레코드 생성)

| 레코드 이름 | 유형 | 값 |
|---|---|---|
| `www` | A | 탄력적 IP |
| (비워둠 = 도메인 자체) | A | 탄력적 IP |

확인(내 PC 명령 프롬프트): `nslookup www.도메인.com` → 탄력적 IP 가 나오면 OK (몇 분 걸릴 수 있음)

## 4. 서버에 코드 받기 (비공개 저장소 → 읽기 전용 배포 키)

```bash
ssh -i 키파일.pem ubuntu@탄력적IP

ssh-keygen -t ed25519 -N "" -f ~/.ssh/id_ed25519
cat ~/.ssh/id_ed25519.pub        # 출력된 한 줄 복사
```

GitHub 저장소 → Settings → **Deploy keys → Add deploy key** → 붙여넣기 (Allow write access 체크 **안 함**)

```bash
git clone git@github.com:brian2001951/BrainLearn_v2.git ~/brainlearn    # 처음 물어보면 yes
cd ~/brainlearn
git checkout demo-prep        # main 에 합친 뒤라면 생략
```

## 5. 설치 (한 줄)

```bash
sudo bash deploy/setup.sh www.도메인.com
```

MySQL·스키마·학습자료 시드, `.env`(DB 비밀번호·SECRET_KEY 무작위 생성, `EEG_SOURCE=none`, `COOKIE_SECURE=1`, `TRUST_PROXY=1`),
파이썬 패키지, 자동 재시작 서비스, HTTPS 까지 끝난다. 끝나면 `https://www.도메인.com` 접속 → 회원가입.
`도메인.com` 으로 들어오면 `www` 로 자동 이동한다.

## 6. 시연 PC에서 헤드셋 연결

1. ThinkGear Connector 켜고 헤드셋 연결
2. 사이트 로그인 → 설정 → **다른 컴퓨터에서 헤드셋 연결** → 토큰 발급 (`bl_...`)
3. 저장소 폴더에서: `run_bridge.bat https://www.도메인.com bl_토큰`
4. `[bridge] 전송 중…` 이 뜨면 사이트 학습 화면에 실시간 뇌파가 나온다

## 운영

| 할 일 | 명령 |
|---|---|
| 앱 로그 보기 | `sudo journalctl -u brainlearn -f` |
| 코드 갱신 | `cd ~/brainlearn && git pull && sudo bash deploy/setup.sh www.도메인.com` |
| 재시작 | `sudo systemctl restart brainlearn` |
| HTTPS 문제 | `sudo journalctl -u caddy -n 50 --no-pager` (대부분 DNS 가 아직 안 퍼졌거나 80/443 이 막힌 경우) |
| DB 백업 | `sudo mysqldump brainlearn > ~/backup_$(date +%F).sql` |
| 개인 임계값 올리기 | 시연 PC의 `models/rule_thresholds/<아이디>.json` 을 서버 `~/brainlearn/models/rule_thresholds/` 로 복사 (`scp`) |

## 한 달 뒤 정리 (안 하면 계속 과금)

1. EC2 인스턴스 **종료(Terminate)**
2. 탄력적 IP **릴리스** (연결 안 된 IP 도 과금됨)
3. Route 53 호스팅 영역 삭제, 도메인 자동 갱신 꺼져 있는지 확인

## 시연 당일 주의

- 클라우드 시연은 **시연 PC 인터넷 + 브리지**가 추가로 필요하다. 강의실 와이파이가 불안하면 로컬 실행(`run_backend.bat`)을 백업으로 준비.
- `calibrate.py`(블록 측정)는 서버와 무관하게 시연 PC에서 ThinkGear Connector 에 직접 붙는다.
