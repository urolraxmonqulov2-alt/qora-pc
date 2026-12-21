@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === Rasmdan haqiqiy 3D buyum: bir martalik o'rnatish ===
echo Kuchli kompyuter kerak (RAM 16 GB tavsiya, video karta 6 GB+ bo'lsa tezroq). Internet, ~6 GB joy, 10-30 daqiqa.
echo.
if exist ".venv312\Scripts\python.exe" (
  ".venv312\Scripts\python.exe" tools_img3d.py --setup %*
) else if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" tools_img3d.py --setup %*
) else (
  where python >nul 2>nul
  if %errorlevel%==0 ( python tools_img3d.py --setup %* ) else (
    where py >nul 2>nul
    if %errorlevel%==0 ( py -3 tools_img3d.py --setup %* ) else ( echo Python topilmadi. python.org dan Python 3.12 o'rnating. )
  )
)
echo.
pause
