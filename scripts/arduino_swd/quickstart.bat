@echo off
REM quickstart.bat - Windows one-shot build/upload/flash.
REM
REM Usage:
REM   set PORT=COM3
REM   quickstart.bat                 -- full pipeline
REM   quickstart.bat idcode          -- just verify connection
REM   quickstart.bat verify-only     -- skip flash, verify only
REM   quickstart.bat erase           -- mass erase only
REM
REM Env:
REM   PORT       - Arduino serial port (required, e.g. COM3)
REM   HEX        - path to HEX file (default: .\PM30225_Demo.hex)
REM   SKIP_BUILD - if set, skip arduino-cli compile/upload

setlocal enabledelayedexpansion

if "%PORT%"=="" (
    echo Missing PORT. Set with: set PORT=COM3
    exit /b 1
)
if "%HEX%"=="" set HEX=.\PM30225_Demo.hex
if "%1"=="" (set STAGE=full) else (set STAGE=%1)

cd /d "%~dp0"

where arduino-cli >nul 2>&1
if errorlevel 1 (
    echo Missing arduino-cli. See README.md for install instructions.
    exit /b 1
)
where python >nul 2>&1
if errorlevel 1 (
    echo Missing python. Install Python 3.8+ and pip install pyserial.
    exit /b 1
)

if not defined SKIP_BUILD (
    echo [1/3] Compiling Arduino sketch...
    arduino-cli compile --fqbn arduino:avr:uno .\swd_slave || exit /b 1

    echo [2/3] Uploading to %PORT%...
    arduino-cli upload -p %PORT% --fqbn arduino:avr:uno .\swd_slave || exit /b 1

    timeout /t 2 /nobreak >nul
)

if /i "%STAGE%"=="idcode" (
    python flash_pm30225.py --port %PORT% --idcode
) else if /i "%STAGE%"=="erase" (
    python flash_pm30225.py --port %PORT% --erase-only
) else if /i "%STAGE%"=="verify-only" (
    if not exist "%HEX%" (echo HEX file not found: %HEX% & exit /b 1)
    python flash_pm30225.py --port %PORT% --hex "%HEX%" --verify-only
) else (
    if not exist "%HEX%" (echo HEX file not found: %HEX% & exit /b 1)
    echo [3/3] Flashing + verify %HEX%...
    python flash_pm30225.py --port %PORT% --hex "%HEX%" --verify
)

echo Done.
