@echo off
setlocal
title Auto Send Radiology Results

:: 1. Configure UTF-8 console and lock working directory to script folder
chcp 65001 >nul
cd /d "%~dp0"

:: 2. Isolate python and Playwright runtime environment
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "PLAYWRIGHT_BROWSERS_PATH=%~dp0browsers"

:: 3. Resolve Pyhton executable (Portable Embeddable first, then local venv)
set "PYTHON_EXE="
if exist "python_embed\python.exe" set "PYTHON_EXE=python_embed\python.exe"
if not defined PYTHON_EXE if exist ".venv\Scripts\python.exe" set "PYTHON_EXE=.venv\Scripts\python.exe"
if not defined PYTHON_EXE if exist "venv\Scripts\python.exe" set "PYTHON_EXE=venv\Scripts\python.exe"

if not defined PYTHON_EXE (
    echo [ERROR] Python runtime not found.
    echo Expected portable runtime at "python_embed\python.exe"
    echo or a virtual environment at ".venv\" / "venv\".
    echo.
    pause
    endlocal & exit /b 1
)

:: 4. Verify required configuration and entry point files
if not exist "main.py" (
    echo [ERROR] Entry point "main.py" not found in "%~dp0".
    echo.
    pause
    endlocal & exit /b 1
)

if not exist "credentials.py" (
    echo [ERROR] Configuration file "credentials.py" not found.
    echo Please copy "credentials_example.py" to "credentials.py" and fill in your credentials.
    echo.
    pause
    endlocal & exit /b 1
)

echo ========================================================
echo      AUTO SEND RADIOLOGY RESULTS - STARTING
echo ========================================================
echo      Runtime : %PYTHON_EXE%
echo.

:: 5. Execute main orchestrator
"%PYTHON_EXE%" "main.py"
set "APP_EXIT=%ERRORLEVEL%"

echo.
echo ========================================================
if "%APP_EXIT%"=="0" goto :on_success

echo COMPLETED WITH WARNINGS OR ERROR [Exit Code: %APP_EXIT%]
echo Check the Status column in Google Sheet
echo ========================================================
echo.
pause
goto :cleanup

:on_success
echo COMPLETED: All queued items were processed successfully
echo ========================================================
echo.
echo Window will close automatically in 8 second...
timeout /t 8
goto :cleanup

:cleanup
endlocal & exit /b %APP_EXIT%