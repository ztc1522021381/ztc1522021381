@echo off
chcp 65001 >nul
rem ============================================================
rem  万新电气生产运营报表 - Windows 一键启动（Windows 10 及以上）
rem
rem  双击即可：优先使用包内 runtime\python.exe（便携 Python，无需建虚拟环境、无需 pip）；
rem  若无 runtime，则检查本机 Python 3.11 及以上（推荐 3.13）- 准备 backend\.venv 并安装依赖（已装则跳过）
rem  - 没有 frontend\dist 时自动构建前端页面（需要 Node.js 并联网）
rem  - 启动后端（仅监听 127.0.0.1:8000，托管 frontend\dist）
rem  - health 就绪后用默认浏览器打开工作台。关闭本窗口即停止服务。
rem
rem  交付包自带 runtime\ 时，评委电脑不装 Python、不联网也能启动。
rem  设置环境变量 WX_NO_PAUSE（任意值）后，失败时不再等待按键。
rem  密钥只从环境变量或本地 .env（仓库根目录或 backend 目录，可选）读取，
rem  本脚本不含、不显示任何密钥。
rem ============================================================
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
if /i "%~1"=="__poll__" goto poll

setlocal EnableExtensions DisableDelayedExpansion
title 万新电气生产运营报表
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
set "BACKEND=%ROOT%\backend"
set "DIST=%ROOT%\frontend\dist"
set "VENV_DIR=%BACKEND%\.venv"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"
set "RUNTIME_PY=%ROOT%\runtime\python.exe"
set "REQ=%BACKEND%\requirements.txt"
set "REQ_MARK=%VENV_DIR%\.requirements.installed"
set "APP_URL=http://127.0.0.1:8000/"
set "HEALTH_URL=http://127.0.0.1:8000/api/health"
set "WX_STOP_FLAG=%TEMP%\wx_report_stop_%RANDOM%%RANDOM%.flag"
set "USE_RUNTIME="

echo ============================================
echo   万新电气生产运营报表  一键启动
echo ============================================
echo.

if not exist "%BACKEND%\" goto no_backend
if not exist "%REQ%" goto no_requirements

rem ---------- 0. 优先使用包内便携 Python ----------
if not exist "%RUNTIME_PY%" goto detect_system_python
"%RUNTIME_PY%" -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
if errorlevel 1 goto runtime_bad_ver
"%RUNTIME_PY%" -c "import uvicorn" >nul 2>nul
if errorlevel 1 goto runtime_no_uvicorn
set "USE_RUNTIME=1"
set "PY_CMD=%RUNTIME_PY%"
set "VENV_PY=%RUNTIME_PY%"
echo [1/4] 已使用包内便携 Python（%RUNTIME_PY%）。
goto python_ok

:detect_system_python
rem ---------- 1. 检查本机 Python 3.11 及以上（推荐 3.13） ----------
set "PY_CMD="
set "PY_LOW="
for %%C in ("py -3.13" "py -3.12" "py -3.11" "py -3" "python" "python3") do if not defined PY_CMD call :try_python %%~C
if defined PY_CMD goto python_ok
goto no_python

:python_ok
if defined USE_RUNTIME goto after_python_msg
echo [1/4] 已找到本机 Python 3.11 及以上版本（%PY_CMD%）。
:after_python_msg

rem ---------- 1.5 前端页面（没有 frontend\dist 时自动构建） ----------
if exist "%DIST%\index.html" goto dist_ok
where node >nul 2>nul
if errorlevel 1 goto no_node
where npm >nul 2>nul
if errorlevel 1 goto no_node
echo [1/4] 正在自动构建前端页面，首次需要联网，约 1 到 3 分钟...
call "%ROOT%\scripts\build_frontend.bat"
if errorlevel 1 goto build_failed
if not exist "%DIST%\index.html" goto build_failed
echo [1/4] 前端页面构建完成。
:dist_ok

rem ---------- 2. 虚拟环境与依赖（便携 runtime 跳过） ----------
if defined USE_RUNTIME (
  echo [2/4] 使用包内运行环境，跳过虚拟环境与 pip 安装。
  goto deps_ok
)
if not exist "%VENV_PY%" goto venv_create
"%VENV_PY%" -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
if not errorlevel 1 goto venv_ok
echo [2/4] 现有虚拟环境的 Python 低于 3.11 或已损坏，正在重建，请稍候...
rmdir /s /q "%VENV_DIR%" >nul 2>nul

:venv_create
echo [2/4] 首次运行，正在创建虚拟环境，请稍候...
%PY_CMD% -m venv "%VENV_DIR%"
if errorlevel 1 goto venv_failed
if not exist "%VENV_PY%" goto venv_failed

:venv_ok
if not exist "%REQ_MARK%" goto deps_install
fc /b "%REQ%" "%REQ_MARK%" >nul 2>nul
if errorlevel 1 goto deps_install
"%VENV_PY%" -c "import uvicorn" >nul 2>nul
if errorlevel 1 goto deps_install
echo [2/4] 依赖已安装，跳过。
goto deps_ok

:deps_install
echo [2/4] 正在安装依赖，首次需要联网下载，可能要几分钟...
"%VENV_PY%" -m pip install --disable-pip-version-check -r "%REQ%"
if errorlevel 1 goto deps_failed
copy /y "%REQ%" "%REQ_MARK%" >nul

:deps_ok
rem ---------- 3. 本地配置（可选） ----------
if exist "%ROOT%\.env" call :load_env "%ROOT%\.env"
if exist "%BACKEND%\.env" call :load_env "%BACKEND%\.env"
set "APP_HOST=127.0.0.1"
set "APP_PORT=8000"
set "FRONTEND_DIST=%DIST%"
if defined LLM_API_KEY goto key_ok
echo [3/4] 未检测到模型密钥配置，启动后将自动使用规则模式（数字仍真实计算）。
echo       如需真模型，请在 backend 目录的 .env 文件中配置后重新启动。
goto key_done
:key_ok
echo [3/4] 已检测到模型密钥配置，内容不会显示。
:key_done

rem ---------- 4. 端口检查与启动 ----------
netstat -ano | findstr /r /c:":8000 .*LISTENING" >nul 2>nul
if errorlevel 1 goto port_free
call :probe
if errorlevel 1 goto port_busy
echo [4/4] 检测到服务已经在运行，直接为您打开浏览器：%APP_URL%
start "" "%APP_URL%"
ping -n 4 127.0.0.1 >nul
endlocal
exit /b 0

:port_free
echo [4/4] 正在启动后端服务，地址 127.0.0.1:8000 ...
echo       浏览器自动打开即表示启动成功。使用期间请不要关闭本窗口，关闭窗口即停止服务。
echo.
if exist "%WX_STOP_FLAG%" del /q "%WX_STOP_FLAG%" >nul 2>nul
start "" /b "%ComSpec%" /c ""%~f0" __poll__"
cd /d "%BACKEND%"
"%VENV_PY%" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
set "EXIT_CODE=%errorlevel%"
echo stopped> "%WX_STOP_FLAG%"
echo.
echo [提示] 后端服务已停止运行，退出码 %EXIT_CODE%。
echo        如果不是您主动关闭的，常见原因有：依赖没有装全、8000 端口被占用、backend 目录不完整。
echo        请把本窗口里的报错信息反馈给交付方。
goto fail

rem ============================================================
rem  失败提示
rem ============================================================
:no_backend
echo [错误] 找不到 backend 目录：%BACKEND%
echo        请确认 start.bat 位于完整项目的 scripts 目录下，不要单独拷贝本文件。
goto fail

:no_requirements
echo [错误] 找不到依赖清单 backend\requirements.txt，项目文件不完整。
goto fail

:runtime_bad_ver
echo [错误] 包内 runtime\python.exe 版本低于 3.11，无法启动。
echo        请向交付方索取完整交付包，或安装本机 Python 3.11 及以上后重试。
goto fail

:runtime_no_uvicorn
echo [错误] 包内 runtime 缺少运行依赖（无法 import uvicorn）。
echo        请向交付方索取完整交付包，或删除 runtime 目录后改用本机 Python 启动。
goto fail

:no_python
echo [错误] 没有检测到 Python 3.11 及以上版本，且未找到包内 runtime\python.exe。
if defined PY_LOW echo        检测到的是 %PY_LOW%，版本过低。
echo        请到 https://www.python.org/downloads/ 下载并安装 Python 3.11 及以上版本（推荐 3.13），
echo        安装时勾选 “Add python.exe to PATH”，装好后重新双击本脚本。
echo        或使用带 runtime\ 目录的完整交付包（无需本机安装 Python）。
echo        运行本程序只需要 Python；仅当没有 frontend\dist 时才需要 Node 来自动构建。
goto fail

:no_node
echo [错误] 当前没有前端页面（frontend\dist），需要先构建，但没有找到 Node.js（node / npm）。
echo        做法一：安装 Node.js 长期支持版（https://nodejs.org/），装完重新双击 start.bat。
echo        做法二：向交付方索取带 frontend\dist 的完整交付包。
goto fail

:build_failed
echo [错误] 前端页面自动构建失败。
echo        请检查网络连接，或按所在网络的要求设置 npm 镜像源后，重新双击 start.bat。
goto fail

:venv_failed
echo [错误] 创建虚拟环境失败。
echo        请确认 Python 安装完整，并且对项目目录有写入权限，然后重试。
goto fail

:deps_failed
echo [错误] 依赖安装失败。
echo        多数是网络原因：请检查网络连接，或按所在网络的要求设置 pip 镜像源后重试。
goto fail

:port_busy
echo [错误] 8000 端口已被其他程序占用，无法启动。
echo        请关闭占用 8000 端口的程序后重试。可在命令行执行下面的命令查看占用者：
echo        netstat -ano ^| findstr :8000
goto fail

:fail
echo.
echo 启动未完成，请按上面的提示处理后重试。
if not defined WX_NO_PAUSE pause
if exist "%WX_STOP_FLAG%" del /q "%WX_STOP_FLAG%" >nul 2>nul
endlocal
exit /b 1

rem ============================================================
rem  子过程：尝试一个 Python 命令，版本不低于 3.11 则记入 PY_CMD；
rem  版本过低时记下第一个检测到的版本号（PY_LOW），用于提示
rem ============================================================
:try_python
call %* -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
if errorlevel 1 goto try_python_low
set "PY_CMD=%*"
goto :eof
:try_python_low
if defined PY_LOW goto :eof
for /f "delims=" %%V in ('%* --version 2^>nul') do if not defined PY_LOW set "PY_LOW=%%V"
goto :eof

rem ============================================================
rem  子过程：加载 .env。只接受 “键=值” 形式的行，已有的环境变量优先，不显示内容
rem ============================================================
:load_env
for /f "usebackq tokens=1,* delims==" %%A in (`findstr /r /b /c:"[A-Za-z_][A-Za-z0-9_]*=" "%~1"`) do if not defined %%A set "%%A=%%B"
goto :eof

rem ============================================================
rem  子过程：探测 health，就绪返回 0。优先用系统自带 curl.exe，没有则用 PowerShell
rem  要求 HTTP 200，且响应体含 wx-report（契约 service 字段）
rem ============================================================
:probe
where curl.exe >nul 2>nul
if errorlevel 1 goto probe_ps
curl.exe -s -f -m 3 --noproxy "*" "%HEALTH_URL%" 2>nul | findstr /i /c:"wx-report" >nul 2>nul
exit /b %errorlevel%
:probe_ps
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 -Uri '%HEALTH_URL%'; if ($r.StatusCode -eq 200 -and $r.Content -match 'wx-report') { exit 0 } else { exit 1 } } catch { exit 1 }" >nul 2>nul
exit /b %errorlevel%

rem ============================================================
rem  后台轮询：health 就绪后用默认浏览器打开；后端已退出则安静结束
rem ============================================================
:poll
set "TRIES=0"
:poll_loop
if exist "%WX_STOP_FLAG%" exit /b 0
call :probe
if not errorlevel 1 goto poll_ready
set /a TRIES+=1
if %TRIES% geq 90 goto poll_timeout
ping -n 2 127.0.0.1 >nul
goto poll_loop
:poll_ready
echo.
echo [完成] 服务已就绪，正在用默认浏览器打开：%APP_URL%
echo        使用期间请保持本窗口打开。
start "" "%APP_URL%"
exit /b 0
:poll_timeout
echo.
echo [错误] 等待 90 秒后服务仍未就绪。
echo        请查看本窗口里后端输出的报错信息；也可以手动在浏览器访问 %APP_URL% 试一试。
exit /b 1
