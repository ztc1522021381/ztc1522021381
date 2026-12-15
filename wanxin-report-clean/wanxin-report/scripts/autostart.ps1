# 《万新电气生产运营报表》开机自启（Windows 任务计划程序；由 install_autostart.bat / uninstall_autostart.bat 调用）
#
# install  ：先检查配置能否启动，再登记开机运行的计划任务 WanxinReport（系统账户、不限运行时长、
#            异常退出后每分钟重试、最多 3 次），并立即启动一次。
# uninstall：停止并删除该任务。
# status   ：显示任务状态。
# 任务执行的是同目录的 start_server.bat service；监听地址、端口、HTTPS、登录方式读 backend\.env。
# 仓库根目录按本脚本所在位置推算，不写死路径。本脚本已经在 Windows 实机验证。
param([ValidateSet('install', 'uninstall', 'status')][string]$Action = 'status')

$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch { }

$TaskName = 'WanxinReport'
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root = [System.IO.Path]::GetFullPath((Join-Path $ScriptDir '..')).TrimEnd('\')
$ServerBat = Join-Path $ScriptDir 'start_server.bat'

function Get-Task { return Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue }

if ($Action -eq 'status') {
    $task = Get-Task
    if ($null -eq $task) { Write-Host "没有登记开机自启任务（$TaskName）。"; exit 0 }
    Write-Host "开机自启任务 $TaskName 当前状态：$($task.State)"
    exit 0
}

if ($Action -eq 'uninstall') {
    $task = Get-Task
    if ($null -eq $task) { Write-Host "没有登记开机自启任务（$TaskName），无需取消。"; exit 0 }
    try { Stop-ScheduledTask -TaskName $TaskName } catch { }
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "已停止并删除开机自启任务 $TaskName。运行库和备份没有变化。"
    Write-Host "如果浏览器里仍能打开本系统，请再运行一次 scripts\stop.bat（需要管理员权限）。"
    exit 0
}

# ---------- install ----------
if (-not (Test-Path -LiteralPath $ServerBat)) {
    Write-Host "[错误] 找不到 $ServerBat，项目文件不完整。"
    exit 1
}
$Py = Join-Path $Root 'runtime\python.exe'
if (-not (Test-Path -LiteralPath $Py)) { $Py = Join-Path $Root 'backend\.venv\Scripts\python.exe' }
if (-not (Test-Path -LiteralPath $Py)) {
    Write-Host '[错误] 找不到运行环境（runtime\python.exe 或 backend\.venv）。'
    exit 1
}

# 先用和计划任务相同的方式检查一次配置，配置不对就不登记
$env:WX_NO_PAUSE = '1'
& cmd.exe /c "`"$ServerBat`" check"
if ($LASTEXITCODE -ne 0) {
    Write-Host '[错误] 当前配置不能启动，没有登记开机自启。请按上面的提示修改 backend\.env 后重试。'
    exit 1
}

$action = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument "/c `"`"$ServerBat`" service`"" -WorkingDirectory $ScriptDir
$trigger = New-ScheduledTaskTrigger -AtStartup
$principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings `
    -Description '万新电气生产运营报表：开机自动启动后端服务' -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName
Write-Host "已登记开机自启任务 $TaskName，并已启动。"
Write-Host '启动情况请看运行库目录下的 logs\service_start.log 和 logs\wx_report.log。'
Write-Host '取消请运行 scripts\uninstall_autostart.bat。'
exit 0
