@echo off
chcp 65001 >nul
rem ============================================================
rem  万新电气生产运营报表 - 安装开机自启
rem
rem  在 Windows「任务计划程序」里登记一个开机自动运行的任务（名称 WanxinReport，以系统账户运行），
rem  电脑开机后不用登录、不用开窗口，服务自动按 backend\.env 的配置启动；异常退出后自动重试 3 次。
rem  这是计划任务，不是 Windows 服务管理器里的「服务」：包内不带服务封装程序，用系统自带能力实现同样的无人值守。
rem  需要管理员权限：请右键本文件，选择「以管理员身份运行」。
rem  注意：本脚本已经在 Windows 实机验证，见 docs\WINDOWS_验收清单.md。
rem ============================================================
setlocal EnableExtensions DisableDelayedExpansion
title 万新电气生产运营报表 - 安装开机自启
net session >nul 2>nul
if errorlevel 1 goto need_admin
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0autostart.ps1" -Action install
set "CODE=%errorlevel%"
echo.
if not defined WX_NO_PAUSE pause
endlocal & exit /b %CODE%

:need_admin
echo [错误] 需要管理员权限。请右键本文件，选择「以管理员身份运行」。
if not defined WX_NO_PAUSE pause
endlocal & exit /b 1
