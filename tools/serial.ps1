# シリアルコンソール(root シェル)でコマンドを 1 つ実行し、出力を表示する。
#   powershell -File tools\serial.ps1 -Cmd "uname -a" [-Wait 秒] [-Port COM5]
param(
  [Parameter(Mandatory = $true)][string]$Cmd,
  [int]$Wait = 10,
  [string]$Port = 'COM5'
)
$p = New-Object System.IO.Ports.SerialPort $Port, 115200, 'None', 8, 'One'
$p.Encoding = [System.Text.Encoding]::UTF8
$p.Open()
try {
  $p.DiscardInBuffer()
  $p.Write("$Cmd; echo __END__ `$?`n")
  $sb = ''
  $t = [Diagnostics.Stopwatch]::StartNew()
  while ($t.Elapsed.TotalSeconds -lt $Wait -and $sb -notmatch "(?m)^__END__ \d+") {
    Start-Sleep -Milliseconds 100
    $sb += $p.ReadExisting()
  }
  $clean = $sb -replace "\x1b\[[0-9;?]*[a-zA-Z]", '' -replace "`r", ''
  $lines = $clean -split "`n" | Select-Object -Skip 1
  if ($clean -match "(?m)^__END__ (\d+)") {
    $lines | Where-Object { $_ -notmatch '^__END__ \d+' -and $_ -notmatch '^root@.*# $' }
    "[exit $($Matches[1])]"
  } else {
    $lines
    "[timeout after ${Wait}s - command may still be running]"
  }
} finally {
  $p.Close()
}
