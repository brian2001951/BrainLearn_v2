@echo off
chcp 65001 > nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")

rem 단위 테스트(DB 불필요) + 실행 중인 서버에 대한 계약 테스트
echo [BrainLearn] 패키지 확인 중...
%PY% -m pip install -q -r requirements-dev.txt
echo.
echo [1/2] 단위 테스트 (DB 없이)
%PY% -m pytest -q
echo.
echo [2/2] 계약 테스트 (서버가 http://localhost:5000 에 떠 있어야 해요)
%PY% backend_handoff\contract_test.py --base http://localhost:5000
pause
