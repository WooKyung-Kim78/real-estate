@echo off
setlocal
pushd "%~dp0" || goto :bad_folder

where node.exe >nul 2>&1 || goto :no_node
where npm.cmd >nul 2>&1 || goto :incompatible_node
node -e "const [major, minor] = process.versions.node.split('.').map(Number); process.exitCode = major > 22 || (major === 22 && minor >= 15) ? 0 : 1;" || goto :incompatible_node

call npm.cmd ci || goto :failed

if not exist ".env" (
    copy /-y ".env.example" ".env" >nul || goto :failed
    echo Set ADMIN_INITIAL_PASSWORD in Notepad. Save .env before starting the app.
    start "" notepad.exe ".env" || goto :failed
) else (
    echo Existing .env was kept.
)

echo Dependencies installed. After saving .env, open the run batch file.
popd
pause
exit /b 0

:no_node
where winget.exe >nul 2>&1 || goto :no_winget
choice /c YN /m "Node.js was not found. Install Node.js 24 LTS with WinGet"
if not "%errorlevel%"=="1" goto :manual_node
winget install --id OpenJS.NodeJS.24 --exact --source winget --interactive || goto :winget_failed
echo Node.js is installed. Close this window and reopen this setup batch file to finish.
popd
pause
exit /b 0

:no_winget
echo WinGet was not found.
goto :manual_node

:winget_failed
echo WinGet could not install Node.js.
goto :manual_node

:incompatible_node
echo This app requires Node.js 22.15 or newer with npm.
:manual_node
echo Install or update to Node.js 24 LTS from https://nodejs.org/ and try again.
goto :failed

:failed
popd
:bad_folder
echo Setup failed. Check the messages above.
pause
exit /b 1
