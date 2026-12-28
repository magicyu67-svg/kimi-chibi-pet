@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY=%CD%\.venv\Scripts\python.exe"

if not exist "%PY%" (
    echo [DesktopPet] 正在创建 Python 3.11 虚拟环境...
    py -3.11 -m venv .venv
    if errorlevel 1 (
        echo [DesktopPet] 未找到 Python 3.11，请先运行 py install 3.11 或安装官方 Python 3.11。
        pause
        exit /b 1
    )
    "%PY%" -m pip install -r requirements.txt
)

"%PY%" tools\prepare_image.py --method floodfill --icon assets\app.ico
if errorlevel 1 (
    echo [DesktopPet] 立绘预处理失败。
    pause
    exit /b 1
)

"%PY%" -m PyInstaller --noconfirm --clean DesktopPet.spec
if errorlevel 1 (
    echo [DesktopPet] 打包失败，请查看上方 PyInstaller 输出。
    pause
    exit /b 1
)

echo.
echo [DesktopPet] 打包完成: %CD%\dist\DesktopPet.exe
echo 提示：可直接把 config.json 和 assets 目录放在 exe 同级目录以覆盖内置配置/立绘。
pause
