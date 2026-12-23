@echo off
rem Zatrzymuje serwer FotoPick dzialajacy w tle (port 8000).
set "PORT=8000"
set "FOUND="
for /f "tokens=5" %%p in ('netstat -ano ^| find ":%PORT% " ^| find "LISTENING"') do (
    taskkill /PID %%p /F >nul 2>&1
    set "FOUND=1"
)
if defined FOUND (
    echo FotoPick zostal zatrzymany.
) else (
    echo FotoPick nie byl uruchomiony.
)
ping -n 3 127.0.0.1 >nul
