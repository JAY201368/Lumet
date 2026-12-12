@echo off
setlocal
cd /d "%~dp0"
py -3.12 windows\build.py %*
if errorlevel 1 (
  echo.
  echo Build failed. See the error above. Please install Python 3.12 x64 with pip and check the network connection.
  pause
  exit /b 1
)
echo.
echo Done: dist\Lumet-Windows-x64.zip
pause
