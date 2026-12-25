@echo off
setlocal
pushd "%~dp0" || exit /b 1
if not exist "node_modules\wrangler\bin\wrangler.js" (
    echo Run npm ci --ignore-scripts in tools\activity first.
    goto failed
)
node admin.mjs dashboard
if errorlevel 1 goto failed
start "" "%LOCALAPPDATA%\iPhoneDesk-activity\dashboard.html"
popd
exit /b 0

:failed
echo No new report was generated. See tools\activity\README.md.
pause
popd
exit /b 1
