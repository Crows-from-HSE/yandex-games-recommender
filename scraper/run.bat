@echo off
rem Full scrape with a progress line: deps go to .venv, data goes to data\
cd /d "%~dp0"
if not exist .venv python -m venv .venv || goto :error
call .venv\Scripts\activate.bat
pip install -q -r requirements.txt || goto :error
set PYTHONUTF8=1
python -m yagames full %*
set RC=%ERRORLEVEL%
pause
exit /b %RC%
:error
echo Setup failed. Python 3.11+ required.
pause
exit /b 1
