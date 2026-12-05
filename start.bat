@echo off
chcp 65001 >nul
title تشغيل سيرفر مشروع أمل (AMAL)

echo ===================================================
echo       جاري تشغيل مشروع أمل (AMAL Platform)...
echo ===================================================
echo.

set "APP_DIR=%~dp0"
set "API_DIR=%APP_DIR%api"

REM 1. التحقق من توفر Python
where python >nul 2>&1
if %ERRORLEVEL% neq 0 (
    echo [خطأ] لم يتم العثور على Python في النظام!
    pause
    exit /b 1
)

REM 2. التحقق من توفر npm
where npm >nul 2>&1
if %ERRORLEVEL% neq 0 (
    echo [خطأ] لم يتم العثور على Node.js / npm في النظام!
    pause
    exit /b 1
)

REM 3. التأكد من ملف الإعدادات للـ API
if not exist "%API_DIR%\.env" (
    if exist "%API_DIR%\.env.example" (
        echo [تجهيز] إنشاء ملف api/.env من النموذج...
        copy "%API_DIR%\.env.example" "%API_DIR%\.env" >nul
    )
)

REM 4. التأكد من ملف الإعدادات للفرونت إند
if not exist "%APP_DIR%\.env.local" (
    if exist "%APP_DIR%\.env.example" (
        echo [تجهيز] إنشاء ملف .env.local للفرونت إند...
        copy "%APP_DIR%\.env.example" "%APP_DIR%\.env.local" >nul
    )
)

REM 5. فحص وتثبيت حزم الفرونت إند في حال أول تشغيل
if not exist "%APP_DIR%\node_modules\" (
    echo [تجهيز] جاري تثبيت مكتبات الفرونت إند لأول مرة [npm install]...
    cd /d "%APP_DIR%" && call npm install
)

REM تحديد أمر بايثون (البيئة الافتراضية إن وُجدت، أو بايثون النظام)
set "PY_CMD=python"
if exist "%API_DIR%\.venv\Scripts\python.exe" (
    set "PY_CMD=%API_DIR%\.venv\Scripts\python.exe"
)

REM 6. تشغيل سيرفر الباك إند (FastAPI) على المنفذ 8000
echo [1/2] جاري تشغيل سيرفر الباك إند (FastAPI على المنفذ 8000)...
start "AMAL - Backend API (Port 8000)" /D "%API_DIR%" cmd /k ""%PY_CMD%" -B -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload"

REM انتظار جاهزية الباك إند فعلياً قبل تشغيل الواجهة لتجنب ECONNREFUSED
echo       - بانتظار جاهزية الباك إند على المنفذ 8000...
powershell -NoProfile -Command "$d=[DateTime]::UtcNow.AddSeconds(90); while([DateTime]::UtcNow -lt $d){ try{ $r=Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8000/health' -TimeoutSec 2; if($r.StatusCode -eq 200){ exit 0 } } catch{} Start-Sleep -Milliseconds 500 }; exit 1" >nul 2>&1
if %ERRORLEVEL% neq 0 echo [تنبيه] استغرق الباك إند وقتاً أطول من المعتاد؛ يمكنك متابعة التقدم في نافذة الباك إند.

REM 7. تشغيل سيرفر الواجهة الأمامية (Vite) على المنفذ 5173
echo [2/2] جاري تشغيل سيرفر الواجهة الأمامية (Vite على المنفذ 5173)...
start "AMAL - Frontend Vite (Port 5173)" /D "%APP_DIR%" cmd /k "npm.cmd run dev"

REM انتظار جاهزية منفذ Vite قبل فتح المتصفح
powershell -NoProfile -Command "$d=[DateTime]::UtcNow.AddSeconds(30); while([DateTime]::UtcNow -lt $d){ try{ $r=Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:5173/' -TimeoutSec 2; if($r.StatusCode -eq 200){ exit 0 } } catch{} Start-Sleep -Milliseconds 500 }; exit 1" >nul 2>&1

echo.
echo ===================================================
echo       تم إطلاق السيرفرات بنجاح!
echo       الواجهة الأمامية : http://localhost:5173
echo       سيرفر الـ API    : http://127.0.0.1:8000
echo       توثيق الـ API   : http://127.0.0.1:8000/docs
echo ===================================================
echo.
echo جاري فتح المتصفح على الموقع...
start http://localhost:5173

echo.
echo ملاحظة: اترك النوافذ المفتوحة للسيرفرات تعمل.
echo اضغط أي مفتاح لإغلاق هذه النافذة فقط...
pause >nul
