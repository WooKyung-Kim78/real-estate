@echo off
setlocal
pushd "%~dp0" || goto :bad_folder

rem Developer/portable setup. Regular users should install the Setup file instead (see README).
set "PY="
call :find_python
if not defined PY goto :no_python

if exist ".venv\Scripts\python.exe" (
    echo Existing .venv was kept.
) else (
    echo Creating virtual environment .venv ...
    %PY% -m venv .venv || goto :failed
)

echo Installing packages. This can take a few minutes...
".venv\Scripts\python.exe" -m pip install --upgrade pip || goto :failed
".venv\Scripts\python.exe" -m pip install -e . || goto :failed

if not exist ".env" (
    copy /-y ".env.example" ".env" >nul || goto :failed
    echo Created .env from .env.example.
) else (
    echo Existing .env was kept.
)

echo.
echo Setup finished. Open the run batch file to start the app.
echo The first administrator account is created in the browser on the first run.
popd
pause
exit /b 0

:find_python
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
if not errorlevel 1 set "PY=py -3" & goto :eof
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
if not errorlevel 1 set "PY=python"
goto :eof

:no_python
echo Python 3.11 or newer was not found.
where winget.exe >nul 2>&1 || goto :no_winget
choice /c YN /m "Install Python 3.13 with WinGet"
if not "%errorlevel%"=="1" goto :manual_python
winget install --id Python.Python.3.13 --exact --source winget --interactive || goto :winget_failed
echo Python is installed. Close this window and reopen this setup batch file to finish.
popd
pause
exit /b 0

:no_winget
echo WinGet was not found.
goto :manual_python

:winget_failed
echo WinGet could not install Python.

:manual_python
echo Install Python 3.13 from https://www.python.org/downloads/ (check "Add python.exe to PATH") and try again.
goto :failed

:failed
popd
:bad_folder
echo Setup failed. Check the messages above.
pause
exit /b 1
