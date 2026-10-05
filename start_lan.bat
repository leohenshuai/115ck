@echo off
chcp 65001 >nul
rem 不打包、直接用 Python 运行（局域网模式）
cd /d "%~dp0"
python proxy115.py --lan --open
pause
