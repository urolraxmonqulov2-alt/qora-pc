@echo off
chcp 65001 >nul
cd /d "%~dp0"
where python >nul 2>nul
if %errorlevel%==0 (
  python ornatish_gologramma.py %*
) else (
  where py >nul 2>nul
  if %errorlevel%==0 ( py ornatish_gologramma.py %* ) else ( echo Python topilmadi. PyCharm ichida: ornatish_gologramma.py ni oching va Run bosing. & pause )
)
