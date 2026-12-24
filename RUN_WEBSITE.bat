@echo off
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo Python 3.10 or newer is required. Install Python and try again.
    pause
    exit /b 1
)
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
if errorlevel 1 (
    echo Python 3.10 or newer is required.
    pause
    exit /b 1
)
where node >nul 2>nul
if errorlevel 1 (
    echo Node.js 20 or newer is required to build the website frontend.
    pause
    exit /b 1
)
where ffmpeg >nul 2>nul
if errorlevel 1 (
    echo FFmpeg is required. Install it and add ffmpeg.exe to PATH.
    pause
    exit /b 1
)
where ffprobe >nul 2>nul
if errorlevel 1 (
    echo FFprobe is required. Install FFmpeg and add ffprobe.exe to PATH.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
    if errorlevel 1 goto failed
)
call ".venv\Scripts\activate.bat"

python -c "import fastapi, uvicorn, multipart, faster_whisper, torch, transformers, cv2, PIL, scipy, pyloudnorm"
if errorlevel 1 (
    python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
    if errorlevel 1 goto failed
    python -m pip install -r requirements.txt
    if errorlevel 1 goto failed
)

if not exist "frontend\node_modules\vite\bin\vite.js" goto install_frontend
if not exist "frontend\node_modules\typescript\bin\tsc" goto install_frontend
if not exist "frontend\node_modules\@vitejs\plugin-react\dist\index.mjs" goto install_frontend
if not exist "frontend\node_modules\lucide-react\dist\lucide-react.d.ts" goto install_frontend
node "frontend\node_modules\esbuild\bin\esbuild" --version >nul 2>nul
if errorlevel 1 goto install_frontend
goto frontend_ready

:install_frontend
pushd frontend
call npm install
if errorlevel 1 goto failed_frontend
popd

:frontend_ready
pushd frontend
call npm run build
if errorlevel 1 goto failed_frontend
popd

echo.
echo Starting Stick Yield Video Studio at http://127.0.0.1:8000
echo Model files are downloaded locally on first use. No paid API is used.
start "Stick Yield API" /min ".venv\Scripts\python.exe" -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
where curl.exe >nul 2>nul
if errorlevel 1 goto open_website
set /a attempts=0
:wait_for_api
curl.exe --fail --silent http://127.0.0.1:8000/api/health >nul 2>nul
if not errorlevel 1 goto open_website
set /a attempts+=1
if %attempts% GEQ 30 goto backend_failed
timeout /t 1 /nobreak >nul
goto wait_for_api

:open_website
start "" http://127.0.0.1:8000
echo The website is open. The API console is minimized; use Ctrl+C there to stop it.
pause
goto finished

:backend_failed
echo The API did not become ready. Check the minimized API console and logs\backend.log.
pause
goto finished

:failed_frontend
popd
:failed
echo.
echo Setup failed. Review the error above, then run RUN_WEBSITE.bat again.
pause
:finished
endlocal
