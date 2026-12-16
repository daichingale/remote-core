@echo off
setlocal
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if exist "%PY%" goto dependencies
where py.exe >nul 2>&1
if errorlevel 1 goto from_path
py -3.12 -c "import tkinter" >nul 2>&1
if errorlevel 1 goto from_path
py -3.12 -m venv .venv
if errorlevel 1 goto setup_failed
goto dependencies
:from_path
where python.exe >nul 2>&1
if errorlevel 1 goto needs_python
python -c "import sys, tkinter; sys.exit(sys.version_info < (3, 12))" >nul 2>&1
if errorlevel 1 goto needs_python
python -m venv .venv
if errorlevel 1 goto setup_failed
:dependencies
if not exist "%PY%" goto setup_failed
"%PY%" -c "import tkinter, PIL, cryptography, qrcode" >nul 2>&1
if not errorlevel 1 goto launch
echo Installing Remote Core dependencies for this folder...
"%PY%" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto setup_failed
:launch
if not exist ".venv\Scripts\pythonw.exe" goto console_launch
start "" ".venv\Scripts\pythonw.exe" "%~dp0remote_core.py"
if errorlevel 1 goto setup_failed
exit /b 0
:console_launch
"%PY%" "%~dp0remote_core.py"
if errorlevel 1 goto setup_failed
exit /b 0
:needs_python
echo Remote Core needs Windows Python 3.12 or newer with Tcl/Tk.
echo Install it from python.org, then launch this file again.
pause
exit /b 1
:setup_failed
echo Setup or launch could not finish. Please copy the error above.
pause
exit /b 1
