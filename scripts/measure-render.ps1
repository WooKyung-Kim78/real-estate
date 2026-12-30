param([string]$Engine = 'fast', [string]$Project = 'samples/project-with-compare.json', [string]$Out = 'out/measure.mp4', [string]$MediaDir = '')
# 렌더 하나를 실행하면서 프로세스 트리(node·Chrome·FFmpeg)의 메모리 합계 최대값, 걸린 시간, 사용한 CPU 시간(초)을 잰다.
# 서버 사양을 정할 때 쓴다. 벽시계 시간은 다른 프로그램이 CPU 를 쓰면 흔들리므로 CPU 시간(cpu=)을 같이 본다.
# 사용법: powershell -File scripts/measure-render.ps1 -Engine fast|chrome -Out out/x.mp4
$env:NODE_OPTIONS = '--use-system-ca'
New-Item -ItemType Directory -Force out | Out-Null
$log = "out/measure-$Engine.log"
$argList = @('run', 'render', '--', '--project', $Project, '--mode', 'review', '--engine', $Engine, '--out', $Out)
if ($MediaDir) { $argList += @('--media-dir', $MediaDir) }
$sw = [Diagnostics.Stopwatch]::StartNew()
$p = Start-Process -FilePath 'npm.cmd' -ArgumentList $argList -PassThru -NoNewWindow -RedirectStandardOutput $log -RedirectStandardError "$log.err"
function Tree([int]$rootPid, $all) {
  $ids = @($rootPid); $queue = @($rootPid)
  while ($queue.Count) { $cur = $queue[0]; $queue = @($queue | Select-Object -Skip 1); foreach ($c in ($all | Where-Object { $_.ParentProcessId -eq $cur })) { $ids += $c.ProcessId; $queue += $c.ProcessId } }
  $ids
}
$peak = 0; $peakList = ''; $cpu = @{}; $names = @{}
while (-not $p.HasExited) {
  $all = Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId
  $ids = Tree $p.Id $all
  $sum = 0
  foreach ($i in $ids) { $pr = Get-Process -Id $i -ErrorAction SilentlyContinue; if ($pr) { $sum += $pr.WorkingSet64; $names[$i] = $pr.ProcessName; $t = $pr.TotalProcessorTime.TotalSeconds; if (-not $cpu.ContainsKey($i) -or $cpu[$i] -lt $t) { $cpu[$i] = $t } } }
  if ($sum -gt $peak) { $peak = $sum; $peakList = ($ids | ForEach-Object { $pr = Get-Process -Id $_ -ErrorAction SilentlyContinue; if ($pr -and $pr.WorkingSet64 -gt 100MB) { '{0}:{1:N0}MB' -f $pr.ProcessName, ($pr.WorkingSet64 / 1MB) } }) -join ' ' }
  Start-Sleep -Milliseconds 500
}
$sw.Stop()
$byName = @{}; foreach ($k in $cpu.Keys) { $n = $names[$k]; if ($n) { $byName[$n] = ($byName[$n] + $cpu[$k]) } }
"engine=$Engine wall={0:N1}s cpu={1:N0}s peakMem={2:N0}MB" -f $sw.Elapsed.TotalSeconds, ($cpu.Values | Measure-Object -Sum).Sum, ($peak / 1MB)
"cpu by process: " + (($byName.GetEnumerator() | Sort-Object Value -Descending | ForEach-Object { '{0}={1:N0}s' -f $_.Key, $_.Value }) -join ' ')
"big at peak: $peakList"
