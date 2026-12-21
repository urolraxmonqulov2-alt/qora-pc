@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Gologramma oynasini Qora Shahzodasiz, to'g'ridan-to'g'ri ochadi (sinash uchun). Rasmni oynaga tashlang.
if exist ".venv312\Scripts\python.exe" (
  ".venv312\Scripts\python.exe" tools_holo.py %*
) else if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" tools_holo.py %*
) else (
  python tools_holo.py %*
)
