@echo off
rem FotoPick - uruchamia aplikacje w tle (bez okna terminala) i otwiera ja w przegladarce.

rem 1) Uruchom ten sam plik ponownie, ale w ukrytym oknie, i od razu zamknij widoczne.
if /i not "%~1"=="--hidden" (
    powershell -NoProfile -WindowStyle Hidden -Command "Start-Process -FilePath '%~f0' -ArgumentList '--hidden' -WindowStyle Hidden"
    exit /b
)

cd /d "%~dp0"
set "PORT=8000"
set "URL=http://127.0.0.1:%PORT%/"
set "LOG=%~dp0fotopick.log"

rem 2) Serwer juz dziala? Wtedy tylko otworz przegladarke.
netstat -an | find ":%PORT% " | find "LISTENING" >nul && goto open

rem 3) Zastosuj ewentualne zmiany bazy danych i uruchom serwer bez okna (pythonw).
rem    Serwer sam wczytuje zmiany w kodzie aplikacji (bez ponownego uruchamiania).
".venv\Scripts\python.exe" manage.py migrate --noinput >> "%LOG%" 2>&1
start "" /B ".venv\Scripts\pythonw.exe" manage.py runserver 127.0.0.1:%PORT% >> "%LOG%" 2>&1

rem 4) Poczekaj (maks. ok. 30 s), az serwer zacznie odpowiadac.
for /l %%i in (1,1,30) do (
    curl -s -o nul "%URL%" && goto open
    ping -n 2 127.0.0.1 >nul
)

:open
if defined FOTOPICK_NO_BROWSER exit /b
start "" "%URL%"
exit /b
