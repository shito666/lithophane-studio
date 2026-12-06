@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Lithophane Studio - full test suite
echo ============================================
echo   1/4  Python test suite (186 cases)
echo ============================================
python lithophane_studio.py --selftest
set PY_OK=%errorlevel%

echo.
echo ============================================
echo   2/4  Web core tests (Node)
echo ============================================
node --version >nul 2>nul
if errorlevel 1 (
  echo [skip] Node.js not found - web tests skipped
  goto :done
)
node web\tests\test_core.js
set CORE_OK=%errorlevel%

echo.
echo ============================================
echo   3/4  Web UI tests (Node + DOM stub)
echo ============================================
node web\tests\test_ui_dom.js
set UI_OK=%errorlevel%

echo.
echo ============================================
echo   4/4  Cross-language 3MF validation (Python)
echo ============================================
python web\tests\cross_check.py
set CC_OK=%errorlevel%

:done
echo.
echo ============================================
echo   Summary:  python=%PY_OK%  core=%CORE_OK%  ui=%UI_OK%  cross=%CC_OK%
echo   (0 = pass; any non-zero above means a failure)
echo ============================================
pause
