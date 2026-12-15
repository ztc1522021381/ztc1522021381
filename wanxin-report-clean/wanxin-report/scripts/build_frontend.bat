@echo off
chcp 65001 >nul
rem ============================================================
rem  万新电气生产运营报表 - 前端构建（Windows 10 及以上）
rem
rem  在 frontend\ 下执行 npm ci 与 npm run build，产物在 frontend\dist。
rem  只有构建前端产物时才需要 Node；直接使用预构建的 dist 时不需要 Node。
rem  本脚本不读取、不显示任何密钥。
rem ============================================================
setlocal EnableExtensions DisableDelayedExpansion
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
set "FRONTEND=%ROOT%\frontend"

if not exist "%FRONTEND%\package.json" (
  echo [错误] 找不到 frontend\package.json，请确认仓库完整
  exit /b 1
)
if not exist "%FRONTEND%\package-lock.json" (
  echo [错误] 找不到 frontend\package-lock.json，npm ci 无法执行
  exit /b 1
)
where node >nul 2>nul
if errorlevel 1 (
  echo [错误] 未找到 Node.js，请先安装 Node 后重试（仅构建需要）
  exit /b 1
)
where npm >nul 2>nul
if errorlevel 1 (
  echo [错误] 未找到 npm，请确认 Node.js 安装完整后重试
  exit /b 1
)

pushd "%FRONTEND%"
if errorlevel 1 (
  echo [错误] 无法进入 %FRONTEND%
  exit /b 1
)

echo [信息] 第 1 步 / 共 2 步：安装前端依赖（npm ci，需要联网）……
call npm ci
if errorlevel 1 (
  echo [错误] npm ci 失败，请检查网络或 npm 镜像源后重试
  popd
  exit /b 1
)

echo [信息] 第 2 步 / 共 2 步：构建前端产物（npm run build）……
call npm run build
if errorlevel 1 (
  echo [错误] npm run build 失败，请根据上方输出排查
  popd
  exit /b 1
)
popd

if not exist "%FRONTEND%\dist\index.html" (
  echo [错误] 构建结束但未找到 frontend\dist\index.html，请检查构建配置
  exit /b 1
)

echo [成功] 前端构建完成，产物目录：frontend\dist
echo [信息] 之后双击 scripts\start.bat 即可由后端托管该产物
exit /b 0
