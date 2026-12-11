@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================
echo   文献阅读助手
echo ============================================
echo.

py -3.12 --version >nul 2>&1
if errorlevel 1 goto nopython

py -3.12 -c "import streamlit, openai, pymupdf, matplotlib" >nul 2>&1
if errorlevel 1 goto install
goto run

:install
echo [首次运行] 正在安装依赖，约 5-10 分钟，请勿关闭窗口…
echo.
py -3.12 -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
if errorlevel 1 goto fail

:run
echo.
echo 启动中，浏览器会自动打开 http://localhost:8501
echo 关闭本窗口即停止服务。
echo.
py -3.12 -m streamlit run frontend.py
pause
exit /b 0

:nopython
echo [错误] 没有找到 Python 3.12。
echo 请先安装：https://www.python.org/downloads/
echo 安装时记得勾选 "Add Python to PATH"。
echo.
pause
exit /b 1

:fail
echo.
echo [错误] 依赖安装失败，通常是网络问题。
echo 可以换镜像重试：
echo   py -3.12 -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
echo.
pause
exit /b 1
