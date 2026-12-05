@echo off
chcp 65001 >nul
title تثبيت وتشغيل مشروع أمل (AMAL) لأول مرة

echo ===================================================
echo     منظومة أمل (AMAL) - التثبيت والتشغيل لأول مرة
echo ===================================================
echo.

set "APP_DIR=%~dp0"
set "API_DIR=%APP_DIR%api"

REM 1. التحقق من توفر Python
where python >nul 2>&1
if %ERRORLEVEL% neq 0 (
    echo [خطأ] لم يتم العثور على Python مثبت في جهازك!
    echo يرجى تحميل وتثبيت Python 3.10+ مع تفعيل خيار (Add Python to PATH) من الرابط:
    echo https://www.python.org/downloads/
    echo.
    pause
    exit /b 1
)

REM 2. التحقق من توفر Node.js و npm
where npm >nul 2>&1
if %ERRORLEVEL% neq 0 (
    echo [خطأ] لم يتم العثور على Node.js / npm في جهازك!
    echo يرجى تحميل وتثبيت إصدار Node.js (LTS) من الرابط:
    echo https://nodejs.org/
    echo.
    pause
    exit /b 1
)

REM 3. التأكد من ملفات البيئة والإعدادات (.env)
echo [1/4] إعداد وتجهيز ملفات البيئة (.env)...
if not exist "%API_DIR%\.env" (
    if exist "%API_DIR%\.env.example" (
        echo       - إنشاء ملف api\.env من النموذج...
        copy "%API_DIR%\.env.example" "%API_DIR%\.env" >nul
    )
)

if not exist "%APP_DIR%\.env.local" (
    if exist "%APP_DIR%\.env.example" (
        echo       - إنشاء ملف .env.local من النموذج...
        copy "%APP_DIR%\.env.example" "%APP_DIR%\.env.local" >nul
    )
)

REM 4. إعداد بيئة البايثون وتثبيت المكتبات
echo [2/4] جاري إعداد بيئة البايثون وتثبيت متطلبات الباك إند...
if not exist "%API_DIR%\.venv\" (
    echo       - جاري إنشاء البيئة الافتراضية (Virtual Environment) في api\.venv...
    python -m venv "%API_DIR%\.venv"
)

if exist "%API_DIR%\.venv\Scripts\python.exe" (
    set "PY_CMD=%API_DIR%\.venv\Scripts\python.exe"
    set "PIP_CMD=%API_DIR%\.venv\Scripts\pip.exe"
) else (
    set "PY_CMD=python"
    set "PIP_CMD=pip"
)

echo       - جاري تثبيت حزم البايثون (pip install -r api\requirements.txt)...
echo       (قد يستغرق بعض الوقت في أول مرة لتحميل الحزم، يرجى الانتظار...)
"%PIP_CMD%" install -r "%API_DIR%\requirements.txt"
if %ERRORLEVEL% neq 0 (
    echo [تنبيه] حدث خطأ أو تحذير أثناء تثبيت بعض حزم البايثون، جاري المتابعة...
)

REM 5. تثبيت حزم ومكتبات الفرونت إند (Node.js)
echo [3/4] جاري تثبيت مكتبات الفرونت إند (npm install)...
echo       (يرجى الانتظار لحين اكتمال التحميل...)
cd /d "%APP_DIR%"
call npm install
if %ERRORLEVEL% neq 0 (
    echo [خطأ] فشل تثبيت حزم npm! يرجى التحقق من اتصال الإنترنت والمحاولة مرة أخرى.
    pause
    exit /b 1
)

REM 6. تشغيل السيرفرات
echo [4/4] جاري تشغيل سيرفرات المشروع...
echo       - تشغيل سيرفر الباك إند (FastAPI على المنفذ 8000)...
start "AMAL - Backend API (Port 8000)" /D "%API_DIR%" cmd /k ""%PY_CMD%" -B -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload"

REM انتظار جاهزية الباك إند فعلياً قبل تشغيل الواجهة لتجنب ECONNREFUSED
echo       - بانتظار جاهزية الباك إند على المنفذ 8000...
powershell -NoProfile -Command "$d=[DateTime]::UtcNow.AddSeconds(90); while([DateTime]::UtcNow -lt $d){ try{ $r=Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8000/health' -TimeoutSec 2; if($r.StatusCode -eq 200){ exit 0 } } catch{} Start-Sleep -Milliseconds 500 }; exit 1" >nul 2>&1
if %ERRORLEVEL% neq 0 echo [تنبيه] استغرق الباك إند وقتاً أطول من المعتاد؛ يمكنك متابعة التقدم في نافذة الباك إند.

echo       - تشغيل سيرفر الواجهة الأمامية (Vite على المنفذ 5173)...
start "AMAL - Frontend Vite (Port 5173)" /D "%APP_DIR%" cmd /k "npm.cmd run dev"

REM انتظار جاهزية منفذ Vite قبل فتح المتصفح
powershell -NoProfile -Command "$d=[DateTime]::UtcNow.AddSeconds(30); while([DateTime]::UtcNow -lt $d){ try{ $r=Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:5173/' -TimeoutSec 2; if($r.StatusCode -eq 200){ exit 0 } } catch{} Start-Sleep -Milliseconds 500 }; exit 1" >nul 2>&1

echo.
echo ===================================================
echo       تم تثبيت وتشغيل المنظومة بنجاح!
echo ===================================================
echo.
echo       الواجهة الأمامية : http://localhost:5173
echo       سيرفر الباك إند  : http://127.0.0.1:8000
echo       توثيق الـ API   : http://127.0.0.1:8000/docs
echo.
echo ملاحظة هامة:
echo في المرات القادمة، يمكنك استخدام ملف start.bat مباشرة للتشغيل السريع
echo دون الحاجة لإعادة التثبيت مرة أخرى.
echo.
echo جاري فتح المتصفح تلقائياً...
start http://localhost:5173

echo.
echo اترك نوافذ السيرفرات المفتوحة قيد العمل.
echo اضغط أي مفتاح لإغلاق هذه النافذة فقط...
pause >nul
