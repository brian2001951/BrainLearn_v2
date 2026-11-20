# 예전 백엔드(v1) — 무엇을 가져다 쓰나

바탕화면 `capstone` 폴더에 있던 예전 백엔드예요. **실제 MindWave2 헤드셋 연결이 확인된 코드**라 새 백엔드에서 그대로 살릴 부분이 있어요.
그대로 실행하는 용도가 아니라 **참고·복사용**이에요. 새 백엔드는 `backend_handoff/BACKEND_GUIDE.md` 구조로 만들어요.

> 저장소에 올리면서 코드에 적혀 있던 DB 비밀번호와 SECRET_KEY는 지웠어요. 둘 다 환경변수로만 받아요.
> 예전 프론트(templates/static), 학습된 모델 파일(models/*.pkl)은 넣지 않았어요.

## 그대로 가져다 쓸 것

| 예전 코드 | 새 백엔드 위치 | 비고 |
|---|---|---|
| `app.py` `eeg_reader()` (TGC TCP 13854, JSON, `\r` 구분, 5초 재연결) | `eeg/reader.py` | **헤드셋 동작 확인됨.** 거의 그대로 |
| `app.py` `process_eeg()` 앞부분 (poorSignalLevel·eSense·eegPower 파싱) | `eeg/reader.py` | 그대로 |
| `app.py` `classify_state()` | `eeg/pipeline.py` | 계약과 같은 기준. 단 신호 불량 경계만 `> 50` → **`>= 50`** (계약) |
| `app.py` `get_stable_state()` 5초 안정화, 코칭 메시지 목록 | `eeg/pipeline.py` | 로직 그대로, 상태 버퍼만 **사용자별**로 |
| `personalize.py` 소프트 라벨링 · CI 지수 · LightGBM 설정 | `ml/train.py`, `ml/features.py` | 아이디어 그대로. 아래 "고칠 것" 반영 |
| `db.py` bcrypt 비밀번호 처리 | `auth.py` | 그대로 (예전 계정은 bcrypt) |

## 고쳐서 써야 할 것

1. **여러 사용자 세션이 섞임** — `eeg_state`·안정화 버퍼가 전역 1개이고, 저장·예측이 `for … break`로 *첫 번째* 진행 중 세션에만 들어가요.
   헤드셋 1대 = PC 1대이니, 그 PC에서 진행 중인 세션 하나에만 저장하고 프레임은 Socket.IO room `user:<id>`로만 보내요(계약 12절).
   목 서버에서 똑같은 버그를 먼저 고쳐 뒀으니 `mock_server.py`의 `Simulator`를 참고하세요.
2. **모델 정확도 95%는 실제 성능이 아니에요** — `clf.score(학습 데이터)`라 자기 채점이에요. 같은 세션의 샘플이 모두 같은 라벨이라 더 부풀려져요.
   새 백엔드는 세션 단위 교차검증(`GroupKFold`)으로 `cv_accuracy`만 화면·보고서에 써요. **발표 자료에 95%를 쓰지 마세요.**
3. **학습·예측 피처가 달라요** — `session_progress`가 학습 땐 0~1 비율, 예측 땐 "경과 분"이에요. 두 곳이 같은 함수를 쓰게 해요(`BACKEND_GUIDE.md` 5절).
4. **뇌파 시각이 FLOAT** — 정밀도가 깨져 한 세션 샘플이 전부 같은 시각으로 저장됐어요. 새 스키마는 `DOUBLE`.
5. **성적(맞은 개수·전체 문항)이 없음** — 새 계약의 핵심 기능이라 세션 종료 API에 추가돼요.
6. **비밀번호·SECRET_KEY 하드코딩** — 저장소 버전에서는 지웠어요. 원래 `capstone` 폴더에는 남아 있으니 그 폴더는 공유하지 마세요.

## 예전 DB 데이터

예전 DB는 이미 새 구조로 옮겼어요(`backend_handoff/tools/migrate_v1_to_v2.sql`). 예전 테이블은 `brainlearn_old`에 그대로 있어요.
예전 모델 파일은 피처 구성이 달라서 새 백엔드에서 다시 학습해야 해요.
