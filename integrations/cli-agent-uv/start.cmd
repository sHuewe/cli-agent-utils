@echo off
setlocal
pushd "%~dp0" || exit /b 1

where uv >nul 2>&1
if errorlevel 1 (
    echo uv is required. Install it first: https://docs.astral.sh/uv/getting-started/installation/ 1>&2
    popd
    exit /b 1
)

uv run --frozen cli-agent --config config.toml --workspace workspace --with-web-ui --with-os-read %*
set "EXIT_CODE=%ERRORLEVEL%"
popd
exit /b %EXIT_CODE%
