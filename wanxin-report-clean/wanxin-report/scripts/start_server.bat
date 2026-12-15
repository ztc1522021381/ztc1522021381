@echo off
chcp 65001 >nul
rem ============================================================
rem  万新电气生产运营报表 - 服务器方式启动（Windows 10 及以上 / Windows Server）
rem
rem  与 start.bat 的区别：不开浏览器；监听地址、端口、HTTPS、登录方式都按 backend\.env 里的配置来，
rem  用于把本系统放在一台常开的电脑上给内网同事使用。配置项见 README「对内网开放」一节。
rem  启动前会检查配置：免口令的模拟身份不允许对本机以外开放；账号口令方式对内网开放必须有 HTTPS。
rem  带参数 service 运行时不等待按键、不输出到窗口（供开机自启的计划任务调用）；带参数 check 只检查配置。
rem  密钥与口令只从环境变量或本地 .env 读取，本脚本不含、不显示任何密钥。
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
if /i "%~1"=="service" set "WX_NO_PAUSE=1"
if not defined WX_HOST set "WX_HOST=127.0.0.1"
if not defined WX_PORT set "WX_PORT=8000"
set "FRONTEND_DIST=%ROOT%\frontend\dist"
cd /d "%BACKEND%"

if /i "%~1"=="check" goto check_only
if /i "%~1"=="service" goto service_mode

title 万新电气生产运营报表 - 服务器方式
"%PY%" -m app.serve --check
if errorlevel 1 goto bad_config
set "TLS_ARGS="
if defined WX_TLS_CERT if defined WX_TLS_KEY set TLS_ARGS=--ssl-certfile "%WX_TLS_CERT%" --ssl-keyfile "%WX_TLS_KEY%"
echo 使用期间请不要关闭本窗口，关闭窗口即停止服务。
echo.
"%PY%" -m uvicorn app.main:app --host %WX_HOST% --port %WX_PORT% %TLS_ARGS%
echo.
echo [提示] 服务已停止运行。如果不是您主动关闭的，请查看运行库目录下 logs\wx_report.log。
if not defined WX_NO_PAUSE pause
endlocal & exit /b 0

:check_only
"%PY%" -m app.serve --check
endlocal & exit /b %errorlevel%

:service_mode
if not exist "%ROOT%\data\logs\" mkdir "%ROOT%\data\logs" >nul 2>nul
"%PY%" -m app.serve --check > "%ROOT%\data\logs\service_start.log" 2>&1
if errorlevel 1 endlocal & exit /b 2
set "TLS_ARGS="
if defined WX_TLS_CERT if defined WX_TLS_KEY set TLS_ARGS=--ssl-certfile "%WX_TLS_CERT%" --ssl-keyfile "%WX_TLS_KEY%"
"%PY%" -m uvicorn app.main:app --host %WX_HOST% --port %WX_PORT% --no-access-log %TLS_ARGS% >nul 2>&1
endlocal & exit /b %errorlevel%

:bad_config
echo.
echo [提示] 请按上面的说明修改 backend\.env 后重新运行本脚本。
if not defined WX_NO_PAUSE pause
endlocal & exit /b 2

:no_python
echo [错误] 找不到运行环境：包内 runtime\python.exe 和 backend\.venv 都不存在。
echo        请使用完整交付包，或先双击 scripts\start.bat 完成一次本机启动。
if not defined WX_NO_PAUSE pause
endlocal & exit /b 1

rem 读取 KEY=VALUE 形式的本地配置；已经在环境里的变量不覆盖
:load_env
for /f "usebackq tokens=1,* delims==" %%A in (`findstr /r /b /c:"[A-Za-z_][A-Za-z0-9_]*=" "%~1"`) do if not defined %%A set "%%A=%%B"
goto :eof
