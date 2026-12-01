@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ==================================================
echo   Ban Loung Primary School - Telegram Bot
echo ==================================================

python -c "import telegram, httpx, dotenv" 2>nul
if errorlevel 1 (
  echo [1/2] Installing required Python packages...
  python -m pip install -r requirements.txt
)

if not exist ".env" (
  copy ".env.example" ".env" >nul
  echo [Info] Created .env from .env.example
)

echo [2/2] Starting Telegram Bot... (Press Ctrl+C to stop)
python bot.py
pause
