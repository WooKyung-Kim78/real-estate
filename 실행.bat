@echo off
setlocal
pushd "%~dp0" || goto :bad_folder

if not exist ".venv\Scripts\python.exe" goto :not_ready
".venv\Scripts\python.exe" -c "import realestate, nicegui, uvicorn" >nul 2>&1 || goto :not_ready

echo Starting the app. The browser opens by itself.
echo Keep this window open while using the app. Press Ctrl+C or close this window to stop.
".venv\Scripts\python.exe" -m realestate %* || goto :failed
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
