@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Lithophane Studio (English)
echo ============================================
echo   Lithophane Studio  (Python desktop GUI)
echo   Language: English
echo ============================================
echo.
python -c "import numpy, PIL" 2>nul
if errorlevel 1 (
  echo [X] Missing dependencies. Run this first:
  echo     pip install -r requirements.txt
  echo.
  pause
  exit /b 1
)
python lithophane_studio.py --lang en %*
if errorlevel 1 (
  echo.
  echo [!] The app exited with an error. Check debug\errors.jsonl
  pause
)
