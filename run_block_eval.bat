@echo off
chcp 65001 > nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
%PY% -m pip install -q -r requirements-backend.txt matplotlib

echo [BrainLearn] calibration_data 폴더의 모든 측정 파일을 평가합니다 (몇 분 걸릴 수 있어요).
%PY% -m ml.block_eval calibration_data/*.csv --save-thresholds --perm 200 %*
echo.
echo 결과 그림·JSON: calibration_results 폴더
start "" calibration_results
pause
