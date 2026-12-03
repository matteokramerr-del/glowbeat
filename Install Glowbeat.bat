@echo off
setlocal EnableExtensions
title Glowbeat setup
cd /d "%~dp0"

set "SRC=%~dp0"
set "DEST=%LOCALAPPDATA%\Glowbeat"
set "APPDIR=%LOCALAPPDATA%\Glowbeat\app"
set "VENV=%LOCALAPPDATA%\Glowbeat\venv"

echo.
echo   Glowbeat setup
echo   This takes a few minutes the first time.
echo.

rem ---- close a running copy so its files can be replaced
if exist "%VENV%\Scripts\pythonw.exe" (
  powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'pythonw.exe' -and $_.CommandLine -like '*run_glowbeat.pyw*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }" >nul 2>&1
)

rem ---- 1. find Python 3.12 or newer (checks known folders first, then the py and python commands)
rem never let the Python install manager start an install while we are only looking
set "PYTHON_MANAGER_AUTOMATIC_INSTALL=false"
set "PYEXE="
for %%D in (Python313 Python312 Python314) do (
  if not defined PYEXE if exist "%LOCALAPPDATA%\Programs\Python\%%D\python.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\%%D\python.exe"
  if not defined PYEXE if exist "%ProgramFiles%\%%D\python.exe" set "PYEXE=%ProgramFiles%\%%D\python.exe"
)
if not defined PYEXE (
  for /d %%D in ("%LOCALAPPDATA%\Python\pythoncore-3.1?-64") do (
    if exist "%%~D\python.exe" set "PYEXE=%%~D\python.exe"
  )
)
if not defined PYEXE (
  for %%V in (3.13 3.12 3.14) do (
    if not defined PYEXE (
      for /f "usebackq delims=" %%E in (`py -%%V "%SRC%pycheck.py" 2^>nul`) do set "PYEXE=%%E"
    )
  )
)
if not defined PYEXE (
  for /f "usebackq delims=" %%E in (`python "%SRC%pycheck.py" 2^>nul`) do set "PYEXE=%%E"
)
call :verify_python
if not defined PYEXE (
  echo Python is not installed. Installing Python 3.13 for your account with winget.
  echo If winget asks you to accept its terms, type Y and press Enter.
  echo.
  winget install -e --id Python.Python.3.13 --scope user
  if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
)
if not defined PYEXE (
  for /d %%D in ("%LOCALAPPDATA%\Python\pythoncore-3.1?-64") do (
    if exist "%%~D\python.exe" set "PYEXE=%%~D\python.exe"
  )
)
call :verify_python
if not defined PYEXE (
  echo.
  echo Could not install Python automatically.
  echo Install Python 3.13 from python.org, then run this file again.
  start "" "https://www.python.org/downloads/windows/"
  pause
  exit /b 1
)
echo Using Python: %PYEXE%

rem ---- 2. copy the app
if exist "%APPDIR%" rmdir /s /q "%APPDIR%"
mkdir "%APPDIR%" >nul 2>&1
xcopy "%SRC%glowbeat" "%APPDIR%\glowbeat" /e /i /q /y >nul
copy /y "%SRC%run_glowbeat.pyw" "%APPDIR%" >nul
copy /y "%SRC%glowbeat.ico" "%APPDIR%" >nul
copy /y "%SRC%requirements.txt" "%APPDIR%" >nul
if not exist "%APPDIR%\run_glowbeat.pyw" (
  echo Copying files failed. Unzip the whole folder first, then run this file from inside it.
  pause
  exit /b 1
)

rem ---- 3. private Python environment with the libraries Glowbeat needs
if not exist "%VENV%\Scripts\python.exe" (
  echo Creating Glowbeat's Python environment...
  "%PYEXE%" -m venv "%VENV%"
)
if not exist "%VENV%\Scripts\python.exe" (
  echo Could not create the Python environment.
  pause
  exit /b 1
)
echo Installing libraries (Qt, numpy, audio, Windows media)...
"%VENV%\Scripts\python.exe" -m pip install --upgrade pip --disable-pip-version-check -q
"%VENV%\Scripts\python.exe" -m pip install -r "%APPDIR%\requirements.txt" --disable-pip-version-check
if errorlevel 1 (
  echo.
  echo Installing libraries failed. Check your internet connection and run this file again.
  pause
  exit /b 1
)

rem ---- 4. Start menu shortcut
set "GB_TARGET=%VENV%\Scripts\pythonw.exe"
set "GB_SCRIPT=%APPDIR%\run_glowbeat.pyw"
set "GB_DIR=%APPDIR%"
set "GB_ICON=%APPDIR%\glowbeat.ico"
powershell -NoProfile -Command "$p=[Environment]::GetFolderPath('Programs'); $s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $p 'Glowbeat.lnk')); $s.TargetPath=$env:GB_TARGET; $s.Arguments=[char]34+$env:GB_SCRIPT+[char]34; $s.WorkingDirectory=$env:GB_DIR; $s.IconLocation=$env:GB_ICON; $s.Description='Edge light that follows your music'; $s.Save()"

echo.
echo   Done. Glowbeat is starting. Look for its icon by the clock
echo   (it may be under the ^^ arrow). Play a song in Apple Music.
echo   You can open it again any time from the Start menu.
echo.
start "" "%VENV%\Scripts\pythonw.exe" "%APPDIR%\run_glowbeat.pyw"
timeout /t 8 >nul
exit /b 0

rem ---- makes sure PYEXE exists and is Python 3.12 or newer, 64 bit; clears it otherwise
:verify_python
if not defined PYEXE exit /b 0
if not exist "%PYEXE%" (
  set "PYEXE="
  exit /b 0
)
set "CHECKED="
for /f "usebackq delims=" %%E in (`call "%PYEXE%" "%SRC%pycheck.py" 2^>nul`) do set "CHECKED=%%E"
if not defined CHECKED set "PYEXE="
exit /b 0
