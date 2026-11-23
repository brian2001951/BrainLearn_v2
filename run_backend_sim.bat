@echo off
rem 헤드셋 없이 시연: 가짜 뇌파(시뮬레이터)로 실제 백엔드를 실행한다. 데이터는 실제 MySQL에 저장된다.
call "%~dp0run_backend.bat" --simulator
