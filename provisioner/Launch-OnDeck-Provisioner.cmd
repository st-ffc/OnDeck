@echo off
setlocal
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Requesting Administrator privileges for raw SD card flashing...
    set "ONDECK_CMD=%~f0"
    set "ONDECK_ARGS=%*"
    powershell.exe -NoProfile -Command "$f=$env:ONDECK_CMD; $a=$env:ONDECK_ARGS; if([string]::IsNullOrWhiteSpace($a)){Start-Process -FilePath $f -Verb RunAs}else{Start-Process -FilePath $f -ArgumentList $a -Verb RunAs}"
    exit /b
)

powershell.exe -NoProfile -ExecutionPolicy Bypass -STA -File "%~dp0OnDeck-Pi-Provisioner.ps1" %*
set EXIT_CODE=%errorlevel%
if %EXIT_CODE% neq 0 (
    echo.
    echo OnDeck Provisioner exited with code %EXIT_CODE%.
    pause
)
exit /b %EXIT_CODE%
