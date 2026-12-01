@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ==================================================
echo   Testing Ban Loung Telegram Bot & Firebase
echo ==================================================
python test_bot_logic.py --live-readonly
echo.
pause
