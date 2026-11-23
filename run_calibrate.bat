@echo off
chcp 65001 > nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")

echo ======================================================================
echo  BrainLearn 뇌파 블록 측정 (약 18분)
echo  ThinkGear Connector 를 켜고 헤드셋을 쓴 상태에서 진행하세요.
echo  이름은 웹 로그인 아이디와 똑같이 쓰면, 평가 후 개인 임계값이 그 계정에 적용됩니다.
echo ======================================================================
set /p NAME=측정 대상 이름(로그인 아이디):
if "%NAME%"=="" (echo 이름이 비었어요. & pause & exit /b 1)
%PY% calibrate.py --name %NAME% %*
pause
