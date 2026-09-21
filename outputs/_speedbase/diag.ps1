$all = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='cmd.exe'"
$lines = @()
foreach ($p in $all) {
    $g = Get-Process -Id $p.ProcessId -ErrorAction SilentlyContinue
    $cpu = 0
    $ws = 0
    if ($g) { $cpu = [math]::Round($g.TotalProcessorTime.TotalSeconds, 0); $ws = [math]::Round($g.WorkingSet64/1MB) }
    $lines += ("{0} pid={1} cpu_s={2} ws_mb={3} parent={4} cmd={5}" -f $p.Name, $p.ProcessId, $cpu, $ws, $p.ParentProcessId, ($p.CommandLine -replace '\s+', ' ').Substring(0, [math]::Min(150, $p.CommandLine.Length)))
}
$lines += 'LOG_TAIL:'
$lines += (Get-Content 'C:\Users\ASUS\Desktop\construction monitoring\outputs\_speedbase\stderr.log' -Tail 8 -ErrorAction SilentlyContinue)
$lines | Set-Content -Path 'C:\Users\ASUS\Desktop\construction monitoring\outputs\_speedbase\diag.txt'
