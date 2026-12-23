@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "APP_PORT=5000"
set "APP_URL=http://127.0.0.1:%APP_PORT%"
set "HEALTH_URL=%APP_URL%/health"

if not exist "logs" mkdir "logs"

set "PY_CMD="
set "PY_FLAGS="
if exist "%~dp0python_runtime\python.exe" (
    set "PY_CMD=%~dp0python_runtime\python.exe"
    set "PY_FLAGS=-s"
    set "PATH=%~dp0python_runtime;%~dp0python_runtime\Lib\site-packages\pywin32_system32;%PATH%"
) else (
    where py >nul 2>&1
    if not errorlevel 1 (
        set "PY_CMD=py"
        set "PY_FLAGS=-3.12"
    ) else (
        where python >nul 2>&1
        if not errorlevel 1 (
            set "PY_CMD=python"
            set "PY_FLAGS="
        )
    )
)

if "%PY_CMD%"=="" (
    echo [ERROR] Python runtime not found. Please keep the python_runtime folder next to Start_Portal.bat.
    pause
    exit /b 1
)

echo ============================================================
echo   Operations Automation Portal - Local Desktop Launcher
echo ============================================================

powershell -NoProfile -Command "try { $r = Invoke-WebRequest -UseBasicParsing -Uri '%HEALTH_URL%' -TimeoutSec 2; if ($r.StatusCode -eq 200) { exit 0 } } catch { exit 1 }" >nul 2>&1
if not errorlevel 1 (
    echo Portal is already running at %APP_URL%. Opening browser...
    start "" "%APP_URL%"
    exit /b 0
)

echo Starting server on %APP_URL% ...
start "Operations Automation Portal Server (Port %APP_PORT%)" /MIN cmd /c ""%PY_CMD%" %PY_FLAGS% "%~dp0run_server.py" --port %APP_PORT% >> "%~dp0logs\portal_server.log" 2>&1"

set /a TRIES=0
:WAIT_LOOP
set /a TRIES+=1
powershell -NoProfile -Command "try { $r = Invoke-WebRequest -UseBasicParsing -Uri '%HEALTH_URL%' -TimeoutSec 2; if ($r.StatusCode -eq 200) { exit 0 } } catch { exit 1 }" >nul 2>&1
if not errorlevel 1 goto SERVER_READY
if %TRIES% GEQ 25 (
    echo [WARNING] Server startup took longer than expected. Check logs\portal_server.log
    start "" "%APP_URL%"
    exit /b 0
)
timeout /t 1 /nobreak >nul
goto WAIT_LOOP

:SERVER_READY
echo Server is ready! Opening %APP_URL% ...
start "" "%APP_URL%"
exit /b 0
