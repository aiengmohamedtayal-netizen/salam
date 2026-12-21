@echo off
title AMAL Platform Server Launcher

echo ===================================================
echo       Starting AMAL Platform...
echo ===================================================
echo.

set "APP_DIR=%~dp0"
set "API_DIR=%APP_DIR%api"

REM 1. Check Python availability
where python >nul 2>&1
if %ERRORLEVEL% neq 0 (
    echo [ERROR] Python was not found on PATH!
    pause
    exit /b 1
)

REM 2. Check npm availability
where npm >nul 2>&1
if %ERRORLEVEL% neq 0 (
    echo [ERROR] Node.js / npm was not found on PATH!
    pause
    exit /b 1
)

REM 3. Ensure backend .env exists
if not exist "%API_DIR%\.env" (
    if exist "%API_DIR%\.env.example" (
        echo [SETUP] Creating api/.env from template...
        copy "%API_DIR%\.env.example" "%API_DIR%\.env" >nul
    )
)

REM 4. Ensure frontend .env.local exists
if not exist "%APP_DIR%\.env.local" (
    if exist "%APP_DIR%\.env.example" (
        echo [SETUP] Creating .env.local for frontend...
        copy "%APP_DIR%\.env.example" "%APP_DIR%\.env.local" >nul
    )
)

REM 5. Install frontend packages on first run if needed
if not exist "%APP_DIR%\node_modules\" (
    echo [SETUP] Installing frontend dependencies for the first time [npm install]...
    cd /d "%APP_DIR%" && call npm install
)

REM Resolve Python command (prefer backend virtualenv if present)
set "PY_CMD=python"
if exist "%API_DIR%\.venv\Scripts\python.exe" (
    set "PY_CMD=%API_DIR%\.venv\Scripts\python.exe"
)

REM 6. Start dedicated local-only OTP monitor window (development only, in-memory UDP)
echo [1/3] Starting OTP monitor window (127.0.0.1:8765)...
start "OTP" /D "%API_DIR%" cmd /k ""%PY_CMD%" -B otp_window.py"

REM 7. Start backend server (FastAPI) on port 8000 (inherits AMAL_OTP_DEV_WINDOW only for this window)
echo [2/3] Starting backend server (FastAPI on port 8000)...
set "AMAL_OTP_DEV_WINDOW=true"
start "AMAL - Backend API (Port 8000)" /D "%API_DIR%" cmd /k ""%PY_CMD%" -B -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload"
set "AMAL_OTP_DEV_WINDOW="

REM Wait for backend health check before starting frontend to avoid ECONNREFUSED
echo       - Waiting for backend readiness on port 8000...
powershell -NoProfile -Command "$d=[DateTime]::UtcNow.AddSeconds(90); while([DateTime]::UtcNow -lt $d){ try{ $r=Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8000/health' -TimeoutSec 2; if($r.StatusCode -eq 200){ exit 0 } } catch{} Start-Sleep -Milliseconds 500 }; exit 1" >nul 2>&1
if %ERRORLEVEL% neq 0 echo [WARN] Backend is taking longer than usual; check the Backend API window for progress.

REM 8. Start frontend server (Vite) on port 5173
echo [3/3] Starting frontend server (Vite on port 5173)...
start "AMAL - Frontend Vite (Port 5173)" /D "%APP_DIR%" cmd /k "npm.cmd run dev"

REM Wait for Vite dev server port before opening browser
powershell -NoProfile -Command "$d=[DateTime]::UtcNow.AddSeconds(30); while([DateTime]::UtcNow -lt $d){ try{ $r=Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:5173/' -TimeoutSec 2; if($r.StatusCode -eq 200){ exit 0 } } catch{} Start-Sleep -Milliseconds 500 }; exit 1" >nul 2>&1

echo.
echo ===================================================
echo       Servers launched successfully!
echo       Frontend UI : http://localhost:5173
echo       Backend API : http://127.0.0.1:8000
echo       API Docs    : http://127.0.0.1:8000/docs
echo ===================================================
echo.
echo Opening browser to http://localhost:5173...
start http://localhost:5173

echo.
echo Note: Keep the Backend and Frontend windows open while using the app.
echo Press any key to close this launcher window...
pause >nul
