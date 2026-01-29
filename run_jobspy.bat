setlocal EnableExtensions
echo Running from: %~dp0
set "SCRIPT_DIR=%~dp0"
set "SCRIPT_DIR_NO_TRAIL=%SCRIPT_DIR:~0,-1%"
for /f "usebackq delims=" %%A in (`wsl wslpath -a "%SCRIPT_DIR_NO_TRAIL%"`) do set "WSL_DIR=%%A"
if not "%WSL_DIR:~-1%"=="/" set "WSL_DIR=%WSL_DIR%/"
echo WSL path: %WSL_DIR%
wsl -e bash -lc "cd '%WSL_DIR%' && .venv/bin/python app.py"
echo Exit code: %errorlevel%
if errorlevel 1 echo Failed to run via WSL.
pause
endlocal
