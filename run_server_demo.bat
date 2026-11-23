@echo off
chcp 65001 > nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")

if not exist ".env" (
  echo [BrainLearn] .env 파일이 없어요.
  echo   1. .env.example 을 복사해서 이름을 .env 로 바꾸세요
  echo   2. DB_URL 의 비밀번호와 SECRET_KEY 를 채우세요
  echo   자세한 순서: backend_handoff\DB_SETUP.md
  pause
  exit /b 1
)

netstat -ano | findstr /r /c:":5000 .*LISTENING" >nul && (
  echo [BrainLearn] 5000번 포트를 이미 쓰는 프로그램이 있어요. 예전 서버 창을 닫고 다시 실행하세요.
  pause
  exit /b 1
)

echo [BrainLearn] 패키지 확인 중...
%PY% -m pip install -q -r requirements.txt
echo [BrainLearn] 시연 모드(헤드셋 없이 시뮬레이터) 서버 실행: http://localhost:5000
echo [BrainLearn] 오류가 나면 이 창의 마지막 Traceback 을 확인하세요.
start "" http://localhost:5000
set EEG_SOURCE=simulator
%PY% app.py
pause
