@echo off
setlocal
pushd "%~dp0" || goto :bad_folder

where node.exe >nul 2>&1 || goto :not_ready
where npm.cmd >nul 2>&1 || goto :not_ready
if not exist ".env" goto :not_ready
if not exist "node_modules\.bin\concurrently.cmd" goto :not_ready

echo Once the server is ready, open http://127.0.0.1:5273 in your browser.
echo Keep this window open while using the app. Press Ctrl+C to stop.
call npm.cmd run dev || goto :failed
popd
exit /b 0

:not_ready
echo Run the setup batch file first.
:failed
popd
:bad_folder
echo The app could not run. Check the messages above.
pause
exit /b 1
