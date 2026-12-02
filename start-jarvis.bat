@echo off
setlocal
title Jarvis Launcher

REM Double-click this file to start Jarvis.
REM It expects the OpenJarvis folder next to this file (made by setup-jarvis-voice.ps1).

cd /d "%~dp0OpenJarvis" 2>nul || (echo Could not find the OpenJarvis folder next to this file. & echo Run setup-jarvis-voice.ps1 first. & pause & exit /b 1)

where uv >nul 2>&1 || (echo uv was not found. If you just installed it, sign out of Windows and back in. & echo Otherwise run setup-jarvis-voice.ps1 first. & pause & exit /b 1)
where ollama >nul 2>&1 || (echo Ollama was not found. If you just installed it, sign out of Windows and back in. & echo Otherwise run setup-jarvis-voice.ps1 first. & pause & exit /b 1)

echo.
echo   J A R V I S
echo   -----------
echo   1 = Browser interface (default, starts in 5 seconds)
echo   2 = Voice chat in this window (press Enter to speak)
echo   3 = Hands-free: say "Hey Jarvis"
echo.
choice /C 123 /T 5 /D 1 /N /M "Choose 1, 2 or 3: "
set pick=%errorlevel%

REM Make sure Ollama is running.
ollama list >nul 2>&1
if errorlevel 1 (
    echo Starting Ollama...
    start "" /min ollama serve
    timeout /t 5 /nobreak >nul
)

if "%pick%"=="2" goto voice
if "%pick%"=="3" goto wake

:gui
echo Starting the Jarvis backend. The first start can take a minute or two...
uv run --extra desktop jarvis start --port 8000
set /a tries=0

:wait
curl.exe -s -o nul http://127.0.0.1:8000/health && goto up
set /a tries+=1
if %tries% geq 90 goto failed
timeout /t 2 /nobreak >nul
goto wait

:up
echo Backend is ready. Opening the browser interface.
echo Keep this window open while you use Jarvis. Close it or press Ctrl+C to stop.
uv run jarvis gui
goto finish

:failed
echo.
echo The backend did not start in time.
echo Check the log file at %USERPROFILE%\.openjarvis\server.log
goto finish

:voice
echo Starting voice chat. Press Enter to speak. Type /quit to exit.
uv run jarvis chat --voice
goto finish

:wake
if not exist "%~dp0jarvis_wake.py" (echo jarvis_wake.py was not found next to this file. Run git pull. & goto finish)
echo Starting hands-free mode. The first start downloads a small package and can take a minute.
echo Say "Hey Jarvis", wait for the beep, then speak. Say "goodbye Jarvis" or press Ctrl+C to stop.
uv run --extra desktop --extra voice --with openwakeword==0.4.0 python "%~dp0jarvis_wake.py"

:finish
echo.
pause
endlocal
