@echo off
chcp 65001 >nul
rem ============================================================
rem  万新电气生产运营报表 - Windows 停止服务（Windows 10 及以上）
rem
rem  只结束本仓库 start.bat 启动的服务（监听 127.0.0.1:8000 的后端及其启动窗口），
rem  不按进程名批量结束，其他 python、node 等程序不受影响。具体判定见同目录的 stop.ps1。
rem  退出码：0 = 已停止或本来没有运行；1 = 8000 端口被其他程序占用，或停止后仍未释放。
rem  设置环境变量 WX_NO_PAUSE（任意值）后，结束时不再等待按键。
rem ============================================================
setlocal EnableExtensions DisableDelayedExpansion
title 万新电气生产运营报表 - 停止服务

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0stop.ps1"
set "STOP_CODE=%errorlevel%"

echo.
if not defined WX_NO_PAUSE pause
endlocal & exit /b %STOP_CODE%
