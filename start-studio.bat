@echo off
setlocal
set "ROOT=%~dp0"
if exist "%ROOT%.venv\Scripts\python.exe" (
    set "PYTHON=%ROOT%.venv\Scripts\python.exe"
) else (
    set "PYTHON=python"
)
"%PYTHON%" "%ROOT%scripts\launch_studio.py" %*
if errorlevel 1 (
    echo.
    echo Studio launcher exited with an error.
    pause
)
