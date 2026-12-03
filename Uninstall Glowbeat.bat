@echo off
setlocal EnableExtensions
title Remove Glowbeat
echo.
echo   This removes Glowbeat, its settings and its Start menu shortcut.
echo   Python itself stays installed.
echo.
choice /c YN /m "Remove Glowbeat now"
if errorlevel 2 exit /b 0

powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'pythonw.exe' -and $_.CommandLine -like '*run_glowbeat.pyw*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }" >nul 2>&1
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v Glowbeat /f >nul 2>&1
powershell -NoProfile -Command "$p=Join-Path ([Environment]::GetFolderPath('Programs')) 'Glowbeat.lnk'; if (Test-Path $p) { Remove-Item $p -Force }" >nul 2>&1
timeout /t 2 >nul
if exist "%LOCALAPPDATA%\Glowbeat" rmdir /s /q "%LOCALAPPDATA%\Glowbeat"
echo.
echo   Glowbeat was removed.
pause
