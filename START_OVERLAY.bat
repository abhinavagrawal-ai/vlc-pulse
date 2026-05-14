@echo off
title VLC Progress Overlay v8.1

:: ── Check Python is installed and in PATH ────────────────────────────────────
where python >nul 2>nul
if %errorlevel% neq 0 (
    echo.
    echo  ┌─────────────────────────────────────────────────────────┐
    echo  │  ERROR — Python was not found on this computer.         │
    echo  │                                                         │
    echo  │  1. Download Python 3.8+ from:                         │
    echo  │       https://www.python.org/downloads/                 │
    echo  │  2. During installation CHECK:  "Add Python to PATH"    │
    echo  │  3. Restart your computer                               │
    echo  │  4. Double-click START_OVERLAY.bat again                │
    echo  └─────────────────────────────────────────────────────────┘
    echo.
    pause
    exit /b 1
)

:: ── Check Python version is 3.8+ ─────────────────────────────────────────────
python -c "import sys; sys.exit(0 if sys.version_info >= (3,8) else 1)" >nul 2>nul
if %errorlevel% neq 0 (
    echo.
    echo  ERROR — Python 3.8 or newer is required.
    echo  Your installed version is too old.
    echo.
    echo  Download the latest Python from:  https://www.python.org/downloads/
    echo.
    pause
    exit /b 1
)

:: ── Launch the overlay ───────────────────────────────────────────────────────
python "%~dp0main.py"

:: ── Handle exit codes ────────────────────────────────────────────────────────
if %errorlevel% equ 0 goto :eof

echo.
echo  ┌─────────────────────────────────────────────────────────────┐
echo  │  VLC Overlay exited with an error.                          │
echo  │                                                             │
echo  │  Common fixes:                                              │
echo  │                                                             │
echo  │  1. Missing libraries — open a terminal and run:           │
echo  │       pip install requests Pillow                           │
echo  │                                                             │
echo  │  2. VLC HTTP not configured — delete overlay_config.json   │
echo  │     next to this file, then run again to re-setup.         │
echo  │                                                             │
echo  │  3. Full error details in:  vlc_overlay.log                │
echo  │     (same folder as this file)                              │
echo  └─────────────────────────────────────────────────────────────┘
echo.
pause
