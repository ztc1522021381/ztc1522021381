@echo off
chcp 65001 >nul
rem ============================================================
rem  万新电气生产运营报表 - 账号管理（账号口令或统一登录方式下使用）
rem
rem  用法（在命令提示符里执行）：
rem    scripts\users.bat list
rem    scripts\users.bat add 账号 --name 姓名 --role filler --line A      填报员要指定产线 A 或 B
rem    scripts\users.bat add 账号 --name 姓名 --role supervisor           生产主管；管理人员用 manager
rem    scripts\users.bat add 账号 --name 姓名 --role manager --no-password 只给统一登录用
rem    scripts\users.bat passwd 账号       重置口令（打印一次性初始口令）
rem    scripts\users.bat disable 账号      停用；enable 启用；unlock 解除锁定
rem  新建和重置时打印的一次性初始口令请当面转交本人，首次登录后必须修改。
rem  注意：本脚本已经在 Windows 实机验证，见 docs\WINDOWS_验收清单.md。
rem ============================================================
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
setlocal EnableExtensions DisableDelayedExpansion
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
set "BACKEND=%ROOT%\backend"
set "PY=%ROOT%\runtime\python.exe"
if not exist "%PY%" set "PY=%BACKEND%\.venv\Scripts\python.exe"
if not exist "%PY%" goto no_python
if exist "%ROOT%\.env" call :load_env "%ROOT%\.env"
if exist "%BACKEND%\.env" call :load_env "%BACKEND%\.env"
cd /d "%BACKEND%"
"%PY%" -m app.users %*
endlocal & exit /b %errorlevel%

:no_python
echo [错误] 找不到运行环境：包内 runtime\python.exe 和 backend\.venv 都不存在。
echo        请使用完整交付包，或先双击 scripts\start.bat 完成一次本机启动。
if not defined WX_NO_PAUSE pause
endlocal & exit /b 1

rem 读取 KEY=VALUE 形式的本地配置；已经在环境里的变量不覆盖
:load_env
for /f "usebackq tokens=1,* delims==" %%A in (`findstr /r /b /c:"[A-Za-z_][A-Za-z0-9_]*=" "%~1"`) do if not defined %%A set "%%A=%%B"
goto :eof
