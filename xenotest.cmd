@echo off
rem One command to run XenoTest: double-click this file, or run xenotest.cmd
setlocal
py -3 -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>nul
if not errorlevel 1 goto use_py
python -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>nul
if not errorlevel 1 goto use_python
echo XenoTest needs Python 3.9 or newer. Install it from python.org, then try again.
pause
exit /b 3
:use_py
py -3 "%~dp0xenotest.py" %*
goto done
:use_python
python "%~dp0xenotest.py" %*
:done
set "CODE=%errorlevel%"
if "%~1"=="" if not "%CODE%"=="0" pause
exit /b %CODE%
