@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" launch.py %*
  goto :result
)
where py >nul 2>nul
if not errorlevel 1 (
  py -3 -c "import sys; assert sys.version_info >= (3,10)" >nul 2>nul
  if not errorlevel 1 (
    py -3 launch.py %*
    goto :result
  )
)
for /d %%P in ("%LocalAppData%\Programs\Python\Python3*") do (
  if exist "%%~fP\python.exe" (
    "%%~fP\python.exe" launch.py %*
    goto :result
  )
)
python launch.py %*
:result
if errorlevel 1 (
  echo Startup failed. See the message above.
  pause
  exit /b 1
)
