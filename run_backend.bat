@echo off
chcp 65001 > nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")

if not exist ".env" (
  copy ".env.example" ".env" >nul
  echo [BrainLearn] .env 파일을 만들었어요. 메모장에서 DB 비밀번호와 SECRET_KEY를 채우고 저장한 뒤 다시 실행하세요.
  start notepad ".env"
  pause
  exit /b 1
)

rem 5000번 포트를 쓰는 예전 서버(목 서버 포함)가 남아 있으면 새 서버가 뜨지 않는다
netstat -ano | findstr /r /c:":5000 .*LISTENING" >nul && (
  echo [BrainLearn] 5000번 포트를 이미 쓰는 프로그램이 있어요. 목 서버나 예전 서버 창을 닫고 다시 실행하세요.
  netstat -ano | findstr /r /c:":5000 .*LISTENING"
  pause
  exit /b 1
)

echo [BrainLearn] 패키지 확인 중...
%PY% -m pip install -q -r requirements-backend.txt
echo [BrainLearn] 실제 백엔드 실행: http://localhost:5000  (서버가 뜨면 브라우저가 자동으로 열려요 - 10초쯤 걸릴 수 있어요)
echo [BrainLearn] 오류가 나면 이 창의 마지막 Traceback 이나 [DB 연결 실패] 안내를 확인하세요.
%PY% app.py --open %*
pause
