@echo off
setlocal
cd /d "%~dp0"
".venv\Scripts\python.exe" -m pip install -e ".[build]"
if errorlevel 1 goto error
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --windowed --name QueenArchiveImporter --paths src --collect-all mutagen desktop_entry.py
if errorlevel 1 goto error
echo Build is in dist\QueenArchiveImporter\QueenArchiveImporter.exe
pause
exit /b 0
:error
echo Build failed. See the error above.
pause
exit /b 1
