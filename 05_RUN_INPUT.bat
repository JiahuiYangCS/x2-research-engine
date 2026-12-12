@echo off
setlocal
set "PYTHONUTF8=1"
pushd "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
    echo Run 01_INSTALL.bat first. 1>&2
    popd
    exit /b 1
)
set "X2_RESEARCH_HOME=%CD%"
choice /C ML /N /M "Mode: [M]ock or [L]ive (default Mock in 10 seconds) " /D M /T 10
if errorlevel 2 (
    ".venv\Scripts\python.exe" -m x2_research.cli run "INPUT\request.json" %*
) else (
    ".venv\Scripts\python.exe" -m x2_research.cli run "INPUT\request.json" --mock %*
)
set "X2_EXIT=%errorlevel%"
echo Exit code %X2_EXIT%
pause
popd
exit /b %X2_EXIT%
