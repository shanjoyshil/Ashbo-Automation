@echo off
setlocal
powershell -NoProfile -Command "$conns = Get-NetTCPConnection -LocalPort 5000 -State Listen -ErrorAction SilentlyContinue; if ($conns) { foreach ($c in $conns) { Stop-Process -Id $c.OwningProcess -Force -ErrorAction SilentlyContinue; Write-Host ('Stopped portal server PID ' + $c.OwningProcess) } } else { Write-Host 'No server running on port 5000.' }"
timeout /t 2 >nul
