<#
.SYNOPSIS
    Installs the Operations Automation Portal as an auto-starting, crash-recovering
    background Windows task (or NSSM Windows Service if nssm.exe is present).
.DESCRIPTION
    Run from PowerShell (Administrator recommended for AtStartup trigger):
        powershell -ExecutionPolicy Bypass -File scripts\install_windows_service.ps1
#>
param(
    [int]$Port = 5000,
    [string]$ServiceName = "OperationsAutomationPortal",
    [switch]$LanAccess
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$LogDir = Join-Path $ProjectRoot "logs"
if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Path $LogDir | Out-Null }

$PortablePython = Join-Path $ProjectRoot "python_runtime\python.exe"
if (Test-Path $PortablePython) {
    $PythonExe = $PortablePython
    $PyArgsPrefix = "-s "
} else {
    $PythonExe = (Get-Command py -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source)
    if (-not $PythonExe) {
        $PythonExe = (Get-Command python -ErrorAction Stop | Select-Object -ExpandProperty Source)
    }
    $PyArgsPrefix = ""
}

$ServerScript = Join-Path $ProjectRoot "run_server.py"
$LanFlag = if ($LanAccess) { " --lan" } else { "" }
$ServerArgs = "${PyArgsPrefix}`"$ServerScript`" --port $Port$LanFlag"

# Prefer NSSM if available on PATH or in scripts/
$Nssm = Get-Command nssm.exe -ErrorAction SilentlyContinue
if ($Nssm) {
    Write-Host "Installing Windows Service via NSSM ($ServiceName)..." -ForegroundColor Cyan
    & $Nssm.Source install $ServiceName $PythonExe $ServerArgs
    & $Nssm.Source set $ServiceName AppDirectory $ProjectRoot
    & $Nssm.Source set $ServiceName AppStdout (Join-Path $LogDir "service_stdout.log")
    & $Nssm.Source set $ServiceName AppStderr (Join-Path $LogDir "service_stderr.log")
    & $Nssm.Source set $ServiceName AppRotateFiles 1
    & $Nssm.Source set $ServiceName AppRotateBytes 10485760
    & $Nssm.Source set $ServiceName Start SERVICE_AUTO_START
    & $Nssm.Source start $ServiceName
    Write-Host "NSSM Service '$ServiceName' installed and started on port $Port." -ForegroundColor Green
    exit 0
}

# Built-in Windows Task Scheduler fallback (requires zero third-party tools)
Write-Host "NSSM not found; registering auto-recovering Windows Scheduled Task '$ServiceName'..." -ForegroundColor Cyan
$Action = New-ScheduledTaskAction -Execute $PythonExe -Argument $ServerArgs -WorkingDirectory $ProjectRoot
$Trigger = New-ScheduledTaskTrigger -AtLogOn
$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 0) `
    -RestartCount 5 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew

Register-ScheduledTask `
    -TaskName $ServiceName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "Operations Automation Portal background server with automatic crash recovery." `
    -Force | Out-Null

Start-ScheduledTask -TaskName $ServiceName
Write-Host "Scheduled Task '$ServiceName' registered and started on port $Port." -ForegroundColor Green
