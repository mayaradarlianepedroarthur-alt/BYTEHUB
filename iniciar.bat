@echo off
cd /d "%~dp0"
if not exist .venv py -m venv .venv || goto :erro
call .venv\Scripts\activate.bat
pip install -q -r requirements-server.txt || goto :erro
echo.
echo  BYTEHUB em http://localhost:8000   (Ctrl+C para parar)
echo.
start "" http://localhost:8000
python app.py
:erro
pause
