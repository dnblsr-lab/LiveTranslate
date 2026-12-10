@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

rem =====================================================================
rem  Live Translate - installer
rem  Message language: LT_LANG=en|pl, otherwise the Windows display
rem  language (or regional format). Polish texts are ASCII on purpose.
rem =====================================================================
call :pick_language
title %M_TITLE%

echo.
echo  ==========================================================
call :say M_HEAD
echo  ==========================================================
echo.

rem ---- 1. Lua plugin for VLC (user profile) ----
set "VLCDIR=%APPDATA%\vlc"
if not exist "%VLCDIR%\lua\extensions" mkdir "%VLCDIR%\lua\extensions"
if not exist "%VLCDIR%\lua\intf" mkdir "%VLCDIR%\lua\intf"
copy /Y "vlc\lua\extensions\live_translate.lua" "%VLCDIR%\lua\extensions\" >nul || goto :fail
copy /Y "vlc\lua\intf\live_translate_intf.lua" "%VLCDIR%\lua\intf\" >nul || goto :fail
> "%VLCDIR%\live_translate_engine.txt" echo %~dp0start_engine.bat
set "M_ARG=%VLCDIR%\lua"
call :say2 M_COPIED M_ARG

rem ---- 2. Python + virtual environment ----
set "PY="
for %%V in (3.12 3.11 3.13 3.10) do (
  if not defined PY (
    py -%%V -c "import sys" >nul 2>&1 && set "PY=py -%%V"
  )
)
if not defined PY (
  python -c "import sys; sys.exit(0 if sys.version_info >= (3,9) else 1)" >nul 2>&1 && set "PY=python"
)
if not defined PY (
  call :say M_NOPY1
  call :say M_NOPY2
  call :say M_NOPY3
  goto :fail
)
set "M_ARG=%PY%"
call :say2 M_PY M_ARG
if not exist ".venv\Scripts\python.exe" (
  %PY% -m venv .venv || goto :fail
)

rem ---- 3. Dependencies ----
call :say M_DEPS
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r engine\requirements.txt || goto :fail

echo.
echo  ==========================================================
call :say M_DONE
call :say M_S1
echo          ollama pull translategemma:12b
call :say M_S2
call :say M_S3
call :say M_S3B
call :say M_S4
echo  ==========================================================
echo.
pause
exit /b 0

:fail
echo.
call :say M_FAIL
pause
exit /b 1

rem ---------------------------------------------------------------------
rem  :say VAR / :say2 VAR1 VAR2 - print variables safely (delayed expansion,
rem  so characters like > ( ) in the texts do not break anything)
:say
setlocal EnableDelayedExpansion
echo(  !%~1!
endlocal
exit /b 0

:say2
setlocal EnableDelayedExpansion
echo(  !%~1! !%~2!
endlocal
exit /b 0

rem ---------------------------------------------------------------------
:pick_language
set "BLANG=en"
if defined LT_LANG (
  if /i "%LT_LANG%"=="pl" set "BLANG=pl"
  goto :lang_chosen
)
set "BLOC=xx"
for /f "tokens=3" %%L in ('reg query "HKCU\Control Panel\International\User Profile" /v Languages 2^>nul ^| find /i "Languages"') do set "BLOC=%%L"
if /i "%BLOC%"=="xx" for /f "tokens=3" %%L in ('reg query "HKCU\Control Panel\International" /v LocaleName 2^>nul ^| find /i "LocaleName"') do set "BLOC=%%L"
if /i "%BLOC:~0,2%"=="pl" set "BLANG=pl"
:lang_chosen
if /i "%BLANG%"=="pl" goto :lang_pl
set "M_TITLE=Live Translate - installation"
set "M_HEAD=Live Translate - real-time subtitles in VLC - installation"
set "M_COPIED=[1/3] VLC plugin copied to"
set "M_NOPY1=[ERROR] Python 3.9 or newer was not found."
set "M_NOPY2=        Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH')"
set "M_NOPY3=        and run install.bat again."
set "M_PY=[2/3] Python:"
set "M_DEPS=[3/3] Installing dependencies (faster-whisper, numpy, soundcard) - this may take a while..."
set "M_DONE=Done. Next steps:"
set "M_S1=1. Install Ollama (https://ollama.com) and download the model:"
set "M_S2=2. Run start_engine.bat (the first start downloads the Whisper model)"
set "M_S3=3. In VLC: View -> Live Translate -> 'Enable subtitle module',"
set "M_S3B=   then close VLC and start it again (only once)"
set "M_S4=4. Play a video: View -> Live Translate -> Start"
set "M_FAIL=Installation aborted - check the messages above."
exit /b 0
:lang_pl
set "M_TITLE=Live Translate - instalacja"
set "M_HEAD=Live Translate - napisy na zywo w VLC - instalacja"
set "M_COPIED=[1/3] Wtyczka VLC skopiowana do"
set "M_NOPY1=[BLAD] Nie znaleziono Pythona 3.9 lub nowszego."
set "M_NOPY2=       Zainstaluj go z https://www.python.org/downloads/ (zaznacz 'Add python.exe to PATH')"
set "M_NOPY3=       i uruchom install.bat ponownie."
set "M_PY=[2/3] Python:"
set "M_DEPS=[3/3] Instaluje zaleznosci (faster-whisper, numpy, soundcard) - to moze chwile potrwac..."
set "M_DONE=Gotowe. Dalsze kroki:"
set "M_S1=1. Zainstaluj Ollame (https://ollama.com) i pobierz model:"
set "M_S2=2. Uruchom start_engine.bat (pierwszy start pobierze model Whisper)"
set "M_S3=3. W VLC: Widok -> Live Translate -> 'Wlacz modul napisow',"
set "M_S3B=   potem zamknij i uruchom VLC ponownie (tylko raz)"
set "M_S4=4. Odtworz film: Widok -> Live Translate -> Start"
set "M_FAIL=Instalacja przerwana - sprawdz komunikaty powyzej."
exit /b 0
