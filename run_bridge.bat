@echo off
chcp 65001 > nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")

rem 서버가 다른 PC/클라우드에 있을 때, 이 PC의 ThinkGear Connector 뇌파를 서버로 보내는 브리지
rem 사용법: run_bridge.bat https://서버주소 bl_토큰   (토큰은 서버의 설정 → "다른 컴퓨터에서 헤드셋 연결"에서 발급)
if "%~1"=="" (
  echo [BrainLearn] 사용법: run_bridge.bat 서버주소 토큰
  echo   예) run_bridge.bat http://192.168.0.10:5000 bl_xxxxxxxx
  pause
  exit /b 1
)
echo [BrainLearn] 패키지 확인 중...
%PY% -m pip install -q -r requirements-bridge.txt
echo [BrainLearn] EEG 브리지 시작: %~1  (ThinkGear Connector 가 켜져 있어야 해요)
%PY% eeg\bridge_client.py --server %~1 --token %~2 %3 %4 %5
pause
