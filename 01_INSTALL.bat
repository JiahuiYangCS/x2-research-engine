@echo off
setlocal
set "PYTHONUTF8=1"
set "PIP_DISABLE_PIP_VERSION_CHECK=1"
pushd "%~dp0" || exit /b 1
if exist ".venv\Scripts\python.exe" goto dependencies
where py.exe >nul 2>&1
if not errorlevel 1 (
    py -3 -c "import sys; sys.exit(sys.version_info < (3,11))" >nul 2>&1
    if not errorlevel 1 (
        py -3 -m venv ".venv"
        if not errorlevel 1 goto dependencies
    )
)
for %%P in (python3.12.exe python3.11.exe python.exe) do (
    %%P -c "import sys; sys.exit(sys.version_info < (3,11))" >nul 2>&1
    if not errorlevel 1 (
        %%P -m venv ".venv"
        if not errorlevel 1 goto dependencies
    )
)
echo Install Python 3.11 or newer from python.org and run this script again.
popd
exit /b 1

:dependencies
".venv\Scripts\python.exe" -m pip install -r "requirements-lock.txt"
if errorlevel 1 goto failure
if exist "dist\x2_research_engine-0.2.0-py3-none-any.whl" (
    ".venv\Scripts\python.exe" -m pip install --no-deps --force-reinstall "dist\x2_research_engine-0.2.0-py3-none-any.whl"
) else (
    ".venv\Scripts\python.exe" -m pip install --no-deps --force-reinstall .
)
if errorlevel 1 goto failure
echo Installation complete. Start with 02_CONFIG.bat or 03_START_TUI.bat.
popd
exit /b 0

:failure
echo Installation failed. Review the pip output above.
popd
exit /b 1
