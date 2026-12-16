@echo off
setlocal
pushd "%~dp0" || exit /b 1

if not exist ".venv\Scripts\python.exe" (
    py -m venv .venv
    if errorlevel 1 (
        popd
        exit /b 1
    )
)

.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 (
    popd
    exit /b 1
)

.venv\Scripts\cli-agent.exe --config config.toml --workspace workspace --with-web-ui --with-os-read %*
set "EXIT_CODE=%ERRORLEVEL%"
popd
exit /b %EXIT_CODE%
