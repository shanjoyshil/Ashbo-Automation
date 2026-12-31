@echo off
setlocal EnableExtensions
cd /d "%~dp0"
set "ROOT=%~dp0"
set "PY="
set "PY_FLAGS="

if exist "%ROOT%python_runtime\python.exe" goto USE_BUNDLED
goto TRY_HOST_PY

:USE_BUNDLED
set "PY=%ROOT%python_runtime\python.exe"
set "PY_FLAGS=-s"
set "PATH=%ROOT%python_runtime;%ROOT%python_runtime\Lib\site-packages\pywin32_system32;%PATH%"
goto RUN

:TRY_HOST_PY
where py >nul 2>&1
if not errorlevel 1 goto USE_PY_LAUNCHER
where python >nul 2>&1
if not errorlevel 1 goto USE_PYTHON
goto NO_PYTHON

:USE_PY_LAUNCHER
set "PY=py"
py -3.12 --version >nul 2>&1
if not errorlevel 1 (
    set "PY_FLAGS=-3.12"
) else (
    set "PY_FLAGS=-3"
)
goto RUN

:USE_PYTHON
set "PY=python"
goto RUN

:NO_PYTHON
echo [ERROR] Portable Python runtime was not found.
echo Keep the 'python_runtime' folder next to Start_Portal.bat.
echo Extract the full ZIP again and run Start_Portal.bat from the extracted folder.
if "%PORTAL_NO_PAUSE%"=="1" exit /b 1
echo.
pause
exit /b 1

:RUN
echo ============================================================
echo   Operations Automation Portal - Local Desktop Launcher
echo ============================================================
"%PY%" %PY_FLAGS% "%ROOT%scripts\portal_launcher.py" %*
set "RC=%ERRORLEVEL%"
if "%RC%"=="0" exit /b 0
echo.
echo Portal could not start. See logs\portal_server.log for details.
if "%PORTAL_NO_PAUSE%"=="1" exit /b %RC%
echo Press any key to close this window...
pause >nul
exit /b %RC%
