@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo The project Python environment is missing. Follow the setup steps in README.md.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" "%~dp0main.py" %*
if errorlevel 1 (
    echo Finance Helper could not start. See the error above.
    pause
    exit /b 1
)
