@echo off
rem One-step build + install for Windows. Python packages stay inside this folder.
rem   windows.bat --game hogwarts               build and install Mode 1
rem   windows.bat --game ff7rebirth --mode 2    build and install (or switch to) Mode 2
rem   windows.bat --game hogwarts --uninstall   remove the mod
rem Everything else is passed on to build_pinyin_subs.py. --dry-run installs nothing.
setlocal
set "root=%~dp0"
set "venv=%root%.venv"

set "python=py -3"
%python% -c "" >nul 2>nul || set "python=python"
%python% -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python 3.9 or newer is required: https://www.python.org/downloads/
    goto :failed
)

rem .ready is written last, so an interrupted setup is simply redone.
if not exist "%root%.cache" mkdir "%root%.cache"
copy /y /b "%root%requirements.txt"+"%root%requirements-oodle.txt" "%root%.cache\requirements.all" >nul
fc /b "%root%.cache\requirements.all" "%venv%\.ready" >nul 2>nul
if not errorlevel 1 goto :run
echo [SETUP] Python packages
if exist "%venv%" rmdir /s /q "%venv%"
%python% -m venv "%venv%" || goto :failed
"%venv%\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -r "%root%requirements.txt" || goto :failed
rem The Oodle decoder, pinned by hash, ready-made wheels only
"%venv%\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check --require-hashes --only-binary :all: -r "%root%requirements-oodle.txt" || goto :failed
copy /y "%root%.cache\requirements.all" "%venv%\.ready" >nul

:run
set "action=--install"
for %%A in (%*) do if /i "%%~A"=="--uninstall" set "action="
"%venv%\Scripts\python.exe" "%root%build_pinyin_subs.py" %action% %* || goto :failed
if "%~1"=="" pause
exit /b 0

:failed
if "%~1"=="" pause
exit /b 1
