@echo off
chcp 65001 >nul
rem ============================================================
rem  万新电气生产运营报表 - 取消开机自启
rem
rem  停止并删除 install_autostart.bat 登记的开机自启任务（名称 WanxinReport），运行库和备份不受影响。
rem  需要管理员权限：请右键本文件，选择「以管理员身份运行」。
rem  注意：本脚本已经在 Windows 实机验证，见 docs\WINDOWS_验收清单.md。
rem ============================================================
setlocal EnableExtensions DisableDelayedExpansion
title 万新电气生产运营报表 - 取消开机自启
net session >nul 2>nul
if errorlevel 1 goto need_admin
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0autostart.ps1" -Action uninstall
set "CODE=%errorlevel%"
echo.
if not defined WX_NO_PAUSE pause
endlocal & exit /b %CODE%

:need_admin
echo [错误] 需要管理员权限。请右键本文件，选择「以管理员身份运行」。
if not defined WX_NO_PAUSE pause
endlocal & exit /b 1
