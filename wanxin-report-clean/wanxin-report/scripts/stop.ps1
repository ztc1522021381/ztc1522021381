# 《万新电气生产运营报表》停止服务（Windows，PowerShell 实现；由 stop.bat 调用）
#
# 只结束本仓库的服务，不按进程名批量结束：
#   1. 监听 8000 端口、命令行含 uvicorn 与 app.main:app 的进程，且它本身或它的父进程
#      是本仓库的 Python：backend\.venv\Scripts\python.exe，或 runtime\python.exe
#      （命令行或可执行文件路径落在 backend\.venv 或 runtime 下）；
#   2. 执行目标就是本仓库 scripts\start.bat 的 cmd.exe（启动窗口及其后台轮询子进程）；
#      命令行里只是提到该路径的 cmd（例如用别的程序打开它）不算。
# 8000 端口被其他程序占用时不结束它，只显示占用者的进程号和名称。
# 此时若还有本仓库的启动窗口，先关闭窗口再立即报告占用者，不等待端口。
# 退出码：0 = 已停止，或服务本来就没有运行；1 = 端口被其他程序占用，或停止后端口仍未释放。
# 仓库根目录按本脚本所在位置推算，不写死路径。

$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch { }

$Port = 8000
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root = [System.IO.Path]::GetFullPath((Join-Path $ScriptDir '..')).TrimEnd('\')
$VenvDir = Join-Path $Root 'backend\.venv'
$VenvPy = Join-Path $VenvDir 'Scripts\python.exe'
$RuntimeDir = Join-Path $Root 'runtime'
$RuntimePy = Join-Path $RuntimeDir 'python.exe'
$StartBat = Join-Path $Root 'scripts\start.bat'

function Test-Contains([string]$Text, [string]$Part) {
    if ([string]::IsNullOrEmpty($Text)) { return $false }
    return ($Text.IndexOf($Part, [System.StringComparison]::OrdinalIgnoreCase) -ge 0)
}

function Get-ListenerPids {
    $pids = @()
    $ok = $false
    try {
        $conns = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction Stop
        foreach ($c in $conns) { $pids += [int]$c.OwningProcess }
        $ok = $true
    } catch {
        # 没有监听者时这里也会报错，再用 netstat 核对一次
    }
    if (-not $ok -or $pids.Count -eq 0) {
        $lines = & netstat.exe -ano -p TCP
        $lines += & netstat.exe -ano -p TCPv6
        foreach ($line in $lines) {
            $cols = ($line.Trim() -split '\s+')
            if ($cols.Count -ge 5 -and $cols[0] -like 'TCP*' -and $cols[3] -eq 'LISTENING' -and $cols[1] -match (':' + $Port + '$')) {
                $pids += [int]$cols[4]
            }
        }
    }
    return @($pids | Where-Object { $_ -gt 0 } | Sort-Object -Unique)
}

function Get-ProcessTable {
    $table = @{}
    foreach ($p in (Get-CimInstance -ClassName Win32_Process)) { $table[[int]$p.ProcessId] = $p }
    return $table
}

function Test-ServerCommand($Proc) {
    if ($null -eq $Proc) { return $false }
    $cmd = [string]$Proc.CommandLine
    return ((Test-Contains $cmd 'uvicorn') -and (Test-Contains $cmd 'app.main:app'))
}

function Test-OwnPython($Proc) {
    if ($null -eq $Proc) { return $false }
    $cmd = [string]$Proc.CommandLine
    if (Test-Contains $cmd $VenvPy) { return $true }
    if (Test-Contains $cmd $RuntimePy) { return $true }
    $exe = [string]$Proc.ExecutablePath
    if (-not [string]::IsNullOrEmpty($exe)) {
        if ($exe.StartsWith($VenvDir + '\', [System.StringComparison]::OrdinalIgnoreCase)) { return $true }
        if ($exe.StartsWith($RuntimeDir + '\', [System.StringComparison]::OrdinalIgnoreCase)) { return $true }
        if ([string]::Equals($exe, $RuntimePy, [System.StringComparison]::OrdinalIgnoreCase)) { return $true }
    }
    return $false
}

# 判定监听进程是否属于本服务：返回要结束的根进程号（本仓库 venv 或 runtime 的 python），不是则返回 0。
# python.exe 可能再拉起基础解释器作为子进程来监听，所以沿父链向上查最多 3 层，
# 每一层都必须是 uvicorn app.main:app 的命令行，不会放宽到任意 python。
function Get-OwnServerRoot([int]$ListenerPid, $Table) {
    $cur = $Table[$ListenerPid]
    $found = 0
    $depth = 0
    while ($null -ne $cur -and $depth -le 3) {
        if (-not (Test-ServerCommand $cur)) { break }
        if (Test-OwnPython $cur) { $found = [int]$cur.ProcessId }
        $parentId = [int]$cur.ParentProcessId
        if ($parentId -le 0 -or $parentId -eq [int]$cur.ProcessId) { break }
        $cur = $Table[$parentId]
        $depth++
    }
    return $found
}

function Stop-Tree([int]$TargetPid) {
    # 重定向交给 cmd 处理：taskkill 向错误输出写内容时（例如进程刚好已退出）不会中断本脚本
    & cmd.exe /d /c "taskkill.exe /PID $TargetPid /T /F >nul 2>&1"
    return ($LASTEXITCODE -eq 0)
}

# 判断一个路径写法规范化后（去引号、统一斜杠、GetFullPath、不分大小写）是否就是目标文件。
# 相对路径无法确定所指，一律不认。
function Test-SamePath([string]$Candidate, [string]$Target) {
    if ([string]::IsNullOrWhiteSpace($Candidate)) { return $false }
    $p = $Candidate.Trim().Trim('"').Replace('/', '\')
    if ($p -notmatch '^([A-Za-z]:\\|\\\\)') { return $false }
    try { $full = [System.IO.Path]::GetFullPath($p) } catch { return $false }
    return [string]::Equals($full, [System.IO.Path]::GetFullPath($Target), [System.StringComparison]::OrdinalIgnoreCase)
}

# 按 cmd 的规则取出 cmd.exe 命令行里“要执行的命令”的第一个词（已去引号）；不是 /c、/k 形态时返回空串。
#   1) 去掉 cmd.exe 本身（可能带路径、带引号）；
#   2) 去掉 /d /s /q /v:on 之类开关，直到 /c 或 /k（/r 等同 /c）；
#   3) 命令以引号开头时：没有 /s、恰好一对引号、引号内含空格且不含特殊字符、并且引号内就是目标文件，
#      则保留这对引号；其余情形去掉首引号和最后一个引号；
#   4) 取第一个词：引号内的空格不分词，遇到空白或 & | < > 结束。
function Get-CmdTargetToken([string]$CommandLine, [string]$KeepQuotedPath) {
    if ([string]::IsNullOrWhiteSpace($CommandLine)) { return '' }
    $rest = $CommandLine.TrimStart()
    if ($rest.StartsWith('"')) {
        $end = $rest.IndexOf('"', 1)
        if ($end -lt 0) { return '' }
        $rest = $rest.Substring($end + 1)
    } else {
        $rest = $rest.Substring(([regex]::Match($rest, '^\S+')).Length)
    }
    $hasS = $false
    $found = $false
    while ($true) {
        $m = [regex]::Match($rest, '^\s*/([A-Za-z])(:[^\s/"]*)?')
        if (-not $m.Success) { break }
        $rest = $rest.Substring($m.Length)
        $sw = $m.Groups[1].Value.ToLowerInvariant()
        if ($sw -eq 'c' -or $sw -eq 'k' -or $sw -eq 'r') { $found = $true; break }
        if ($sw -eq 's') { $hasS = $true }
    }
    if (-not $found) { return '' }
    $cmdText = $rest.Trim()
    if ($cmdText.StartsWith('"')) {
        $keep = $false
        if (-not $hasS -and ($cmdText.Split('"').Count - 1) -eq 2) {
            $inner = $cmdText.Substring(1, $cmdText.IndexOf('"', 1) - 1)
            if ($inner -match '\s' -and $inner -notmatch '[&<>()@^|]' -and (Test-SamePath $inner $KeepQuotedPath)) { $keep = $true }
        }
        if (-not $keep) {
            $last = $cmdText.LastIndexOf('"')
            if ($last -gt 0) { $cmdText = $cmdText.Substring(1, $last - 1) + $cmdText.Substring($last + 1) }
            else { $cmdText = $cmdText.Substring(1) }
        }
    }
    $cmdText = $cmdText.TrimStart(' ', "`t", '@')
    $sb = New-Object System.Text.StringBuilder
    $inQuote = $false
    foreach ($ch in $cmdText.ToCharArray()) {
        if ($ch -eq [char]'"') { $inQuote = -not $inQuote; continue }
        if (-not $inQuote -and ([char]::IsWhiteSpace($ch) -or '&|<>'.IndexOf($ch) -ge 0)) { break }
        [void]$sb.Append($ch)
    }
    return $sb.ToString()
}

# cmd.exe 的执行目标是否就是本仓库的 start.bat（后面可以带参数，例如 __poll__）。
# 命令行里只是提到该路径（例如用记事本打开它、echo 它、写在 rem 后面）不算。
function Test-StartWindowCommand([string]$CommandLine, [string]$StartBatPath) {
    return (Test-SamePath (Get-CmdTargetToken $CommandLine $StartBatPath) $StartBatPath)
}

# 逐个显示占用者的进程号和名称（只显示，不结束）
function Write-Occupants($Pids, $Table) {
    foreach ($fp in $Pids) {
        $name = '未知'
        if ($Table.ContainsKey($fp)) { $name = [string]$Table[$fp].Name }
        Write-Output ('       进程号 ' + $fp + '，名称 ' + $name)
    }
}

$table = Get-ProcessTable
$listeners = Get-ListenerPids

$ownRoots = @()
$ownListeners = @()
$foreign = @()
foreach ($lp in $listeners) {
    $rootPid = Get-OwnServerRoot $lp $table
    if ($rootPid -gt 0) { $ownRoots += $rootPid; $ownListeners += $lp } else { $foreign += $lp }
}
$ownRoots = @($ownRoots | Sort-Object -Unique)

# 本仓库 start.bat 的启动窗口与后台轮询进程（不包括本脚本自己的进程链）
$selfChain = @{}
$walk = $table[[int]$PID]
$guard = 0
while ($null -ne $walk -and $guard -lt 10) {
    $selfChain[[int]$walk.ProcessId] = $true
    $walk = $table[[int]$walk.ParentProcessId]
    $guard++
}
$startWindows = @()
foreach ($p in $table.Values) {
    if ([string]$p.Name -ieq 'cmd.exe' -and (Test-StartWindowCommand ([string]$p.CommandLine) $StartBat) -and -not $selfChain.ContainsKey([int]$p.ProcessId)) {
        $startWindows += [int]$p.ProcessId
    }
}

if ($ownRoots.Count -eq 0 -and $startWindows.Count -eq 0 -and $foreign.Count -eq 0) {
    Write-Output '[信息] 服务没有在运行，无需停止。'
    exit 0
}

foreach ($rp in $ownRoots) {
    Write-Output ('[信息] 正在停止本服务（进程号 ' + $rp + '）...')
    if (-not (Stop-Tree $rp)) { Write-Output ('[提示] 结束进程 ' + $rp + ' 时未成功，稍后再确认端口状态。') }
}
# 启动窗口是我们自己的：即使端口被其他程序占着，也先把它关掉
foreach ($wp in $startWindows) {
    $still = Get-CimInstance -ClassName Win32_Process -Filter ('ProcessId = ' + $wp)
    if ($null -ne $still) {
        Write-Output ('[信息] 正在关闭 start.bat 启动窗口（进程号 ' + $wp + '）...')
        [void](Stop-Tree $wp)
    }
}

# 没有本服务在监听：不需要等待端口，直接给出结论。占用者只显示，不结束。
if ($ownRoots.Count -eq 0) {
    if ($foreign.Count -gt 0) {
        Write-Output ('[错误] ' + $Port + ' 端口被其他程序占用，不是本服务，不会结束它：')
        Write-Occupants $foreign $table
        exit 1
    }
    $now = @(Get-ListenerPids)
    if ($now.Count -eq 0) {
        Write-Output ('[成功] 已关闭 start.bat 启动窗口，服务已停止，' + $Port + ' 端口未被占用。')
        exit 0
    }
    Write-Output ('[错误] ' + $Port + ' 端口被其他程序占用，不是本服务，不会结束它：')
    Write-Occupants $now (Get-ProcessTable)
    exit 1
}

# 我们停掉了本服务：轮询确认它的监听已经消失，最多 15 秒。
# 只等属于本服务的监听者，已判定为其他程序的监听者不参与等待。
$deadline = (Get-Date).AddSeconds(15)
$current = @(Get-ListenerPids)
$stillOwn = @($current | Where-Object { $ownListeners -contains $_ })
while ($stillOwn.Count -gt 0 -and (Get-Date) -lt $deadline) {
    Start-Sleep -Milliseconds 500
    $current = @(Get-ListenerPids)
    $stillOwn = @($current | Where-Object { $ownListeners -contains $_ })
}

if ($stillOwn.Count -gt 0) {
    Write-Output ('[错误] 已尝试停止本服务，但 ' + $Port + ' 端口仍未释放：')
    Write-Occupants $stillOwn (Get-ProcessTable)
    exit 1
}
if ($current.Count -gt 0) {
    Write-Output '[信息] 本服务已停止。'
    Write-Output ('[错误] ' + $Port + ' 端口仍被其他程序占用，不是本服务，不会结束它：')
    Write-Occupants $current (Get-ProcessTable)
    exit 1
}
Write-Output ('[成功] 服务已停止，' + $Port + ' 端口已释放。')
exit 0
