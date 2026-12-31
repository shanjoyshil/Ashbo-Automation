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
goto RUN

:TRY_HOST_PY
where py >nul 2>&1
if not errorlevel 1 goto USE_PY_LAUNCHER
where python >nul 2>&1
if not errorlevel 1 goto USE_PYTHON
goto FALLBACK_POWERSHELL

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

:RUN
"%PY%" %PY_FLAGS% "%ROOT%scripts\portal_launcher.py" --stop
exit /b %ERRORLEVEL%

:FALLBACK_POWERSHELL
powershell -NoProfile -Command "$conns = Get-NetTCPConnection -LocalPort 5000 -State Listen -ErrorAction SilentlyContinue; if ($conns) { foreach ($c in $conns) { Stop-Process -Id $c.OwningProcess -Force -ErrorAction SilentlyContinue; Write-Host ('Stopped portal server PID ' + $c.OwningProcess) } } else { Write-Host 'No server running on port 5000.' }"
timeout /t 2 >nul
exit /b 0
