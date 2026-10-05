@echo off
chcp 65001 >nul
rem 在 Windows 上双击运行，生成 dist\115CK.exe（需已安装 Python 3.10+）
python -m pip install --upgrade pip pyinstaller cryptography || exit /b 1
python -m PyInstaller --noconfirm --clean --onefile --console --name 115CK --icon icon.ico ^
  --add-data "index.html;." --add-data "sw.js;." --add-data "manifest.webmanifest;." ^
  --add-data "icon-192.png;." --add-data "icon-512.png;." --add-data "apple-touch-icon.png;." ^
  proxy115.py || exit /b 1
echo.
echo 完成：dist\115CK.exe
