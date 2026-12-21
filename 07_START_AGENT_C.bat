@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
".venv\Scripts\python.exe" integrations\search-services\local.py
if errorlevel 1 (
    echo Check installation in README_SEARCH_TOOLS.md
    pause
    exit /b 1
)
set "SEARXNG_URL=http://127.0.0.1:8888"
set "VANE_URL=http://127.0.0.1:3000"
call 04_START_WEB.bat --server.port 8503
popd
