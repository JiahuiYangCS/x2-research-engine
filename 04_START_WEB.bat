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
".venv\Scripts\python.exe" -m streamlit run "app.py" --server.address 127.0.0.1 %*
set "X2_EXIT=%errorlevel%"
popd
exit /b %X2_EXIT%
