@echo off
rem Updates the libraries used by the app. A newer 'lupa' brings a newer LuaJIT, which may understand the Lua syntax
rem used by the latest Path of Building versions.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Run install.bat first.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m pip install --upgrade --only-binary lupa -r requirements.txt
echo.
echo Done. Start the app again - skipped Path of Building versions are retried automatically when LuaJIT changed.
pause
