@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
call :pick_language
title Live Translate - %M_ENGINE%

if not exist ".venv\Scripts\python.exe" (
  call :say M_RUN_INSTALL
  pause
  exit /b 1
)

rem Extra options can be added after the file name, e.g.:
rem   start_engine.bat --asr-model medium
rem   start_engine.bat --asr-backend dummy      (test without the Whisper model)
rem   start_engine.bat --lang en                (interface language: en / pl)
".venv\Scripts\python.exe" engine\live_translate_engine.py %*

echo.
call :say M_STOPPED
pause
exit /b 0

rem ---------------------------------------------------------------------
:say
setlocal EnableDelayedExpansion
echo(!%~1!
endlocal
exit /b 0

rem ---------------------------------------------------------------------
rem  Message language: LT_LANG=en|pl, otherwise the Windows display language
rem  (or regional format). The engine detects its own language the same way.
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
set "M_ENGINE=engine"
set "M_RUN_INSTALL=Run install.bat first."
set "M_STOPPED=Engine stopped."
exit /b 0
:lang_pl
set "M_ENGINE=silnik"
set "M_RUN_INSTALL=Najpierw uruchom install.bat."
set "M_STOPPED=Silnik zatrzymany."
exit /b 0
