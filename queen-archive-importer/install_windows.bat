@echo off
setlocal
cd /d "%~dp0"
py -3.12 -m venv .venv
if errorlevel 1 goto error
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto error
".venv\Scripts\python.exe" -m pip install -e ".[test]"
if errorlevel 1 goto error
echo Installation complete. Run run_windows.bat
pause
exit /b 0
:error
echo Installation failed. See the error above. Python 3.12 is required by this launcher.
pause
exit /b 1
