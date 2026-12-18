@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if not exist "..\.venv\Scripts\pythonw.exe" goto :missing
"..\.venv\Scripts\python.exe" -B -c "import desk" || goto :missing
start "" "%~dp0..\.venv\Scripts\pythonw.exe" -B "%~dp0desk.py"
exit /b 0
:missing
echo Run Setup.cmd in this folder before launching iPhone Desk.
pause
exit /b 1
