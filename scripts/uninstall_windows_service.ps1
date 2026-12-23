<#
.SYNOPSIS
    Stops and removes the Operations Automation Portal Windows Service / Scheduled Task.
#>
param(
    [string]$ServiceName = "OperationsAutomationPortal"
)

$ErrorActionPreference = "SilentlyContinue"
$Nssm = Get-Command nssm.exe -ErrorAction SilentlyContinue
if ($Nssm -and (Get-Service -Name $ServiceName -ErrorAction SilentlyContinue)) {
    & $Nssm.Source stop $ServiceName
    & $Nssm.Source remove $ServiceName confirm
    Write-Host "Removed NSSM service '$ServiceName'." -ForegroundColor Yellow
}

if (Get-ScheduledTask -TaskName $ServiceName -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $ServiceName
    Unregister-ScheduledTask -TaskName $ServiceName -Confirm:$false
    Write-Host "Removed Scheduled Task '$ServiceName'." -ForegroundColor Yellow
}
