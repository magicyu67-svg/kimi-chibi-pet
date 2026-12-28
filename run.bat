@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYW=%CD%\.venv\Scripts\pythonw.exe"
set "PY=%CD%\.venv\Scripts\python.exe"

if not exist "%PYW%" (
    echo [DesktopPet] 首次运行，正在创建 Python 3.11 虚拟环境...
    py -3.11 -m venv .venv
    if errorlevel 1 (
        echo [DesktopPet] 未找到 Python 3.11，请先安装 Python 3.11 或执行: py install 3.11
        pause
        exit /b 1
    )
    "%PY%" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [DesktopPet] 依赖安装失败，请检查网络或镜像源。
        pause
        exit /b 1
    )
)

start "KDesktopPet" "%PYW%" -m pet --config "%CD%\config.json" %*
exit /b 0
