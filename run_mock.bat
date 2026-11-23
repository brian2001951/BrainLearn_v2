@echo off
chcp 65001 > nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")

rem 5000번 포트를 쓰는 예전 서버가 남아 있으면 새 코드가 아니라 옛 서버가 응답한다
netstat -ano | findstr /r /c:":5000 .*LISTENING" >nul && (
  echo [BrainLearn] 5000번 포트를 이미 쓰는 프로그램이 있어요. 예전 서버 창을 닫고 다시 실행하세요.
  netstat -ano | findstr /r /c:":5000 .*LISTENING"
  pause
  exit /b 1
)

echo [BrainLearn] 패키지 확인 중...
%PY% -m pip install -q -r requirements.txt
echo [BrainLearn] 목 서버 실행: http://localhost:5000
echo [BrainLearn] 오류가 나면 이 창의 마지막 Traceback을 확인하세요.
start "" http://localhost:5000
%PY% mock_server.py
pause
