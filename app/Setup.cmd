@echo off
setlocal
cd /d "%~dp0.." || exit /b 1
echo iPhone Desk - Windows setup
echo This creates a Python 3.13 environment in .venv and installs requirements.txt.
echo You only need to run this once per checkout or when the lockfile changes.
if not exist "requirements.txt" goto :missing
if exist ".venv\Scripts\python.exe" goto :install
py -3.13 -c "import sys; assert sys.version_info[:2] == (3,13)" >nul 2>&1
if errorlevel 1 goto :plain
py -3.13 -m venv .venv || goto :failed
goto :install

:plain
python -c "import sys; assert sys.version_info[:2] == (3,13)" >nul 2>&1
if errorlevel 1 goto :python
python -m venv .venv || goto :failed

:install
".venv\Scripts\python.exe" -I -c "import struct,sys; sys.exit(0 if sys.version_info[:2] == (3,13) and struct.calcsize('P') == 8 else 1)" || goto :python
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check --only-binary=:all: --require-hashes --requirement requirements.txt || goto :failed
".venv\Scripts\python.exe" -m pip check || goto :failed
".venv\Scripts\python.exe" -B -X utf8 "app\selfcheck.py" || goto :failed
echo Ready. Open app\iPhoneDesk.cmd to choose your iPhone.
pause
exit /b 0

:missing
echo Extract the entire project before running app\Setup.cmd.
goto :failed
:python
echo This project uses Python 3.13 x64 for Windows. See README.md for details.
:failed
echo Setup did not finish. Check the error above before retrying.
pause
exit /b 1
