# PC のファイルを、シリアルコンソール経由で端末に書き込む(小さいファイル向け)。
#   & tools\push.ps1 -Local tools\say.py -Remote /opt/voice-assistant/tools/say.py
param(
  [Parameter(Mandatory = $true)][string]$Local,
  [Parameter(Mandatory = $true)][string]$Remote,
  [string]$Port = 'COM5'
)
$bytes = [IO.File]::ReadAllBytes((Resolve-Path $Local))
$b64 = [Convert]::ToBase64String($bytes, 'InsertLineBreaks') -split "`r`n"
$sha = (Get-FileHash (Resolve-Path $Local) -Algorithm SHA256).Hash.ToLower()
$p = New-Object System.IO.Ports.SerialPort $Port, 115200, 'None', 8, 'One'
$p.Open()
try {
  $p.Write("stty -echo; cat > /tmp/push.b64 <<'EOF'`n"); Start-Sleep -Milliseconds 500
  foreach ($l in $b64) { $p.Write("$l`n"); Start-Sleep -Milliseconds 15 }
  $p.Write("EOF`n"); Start-Sleep -Milliseconds 500
  $p.Write("stty echo`n"); Start-Sleep -Milliseconds 500
  $p.DiscardInBuffer()
} finally { $p.Close() }
$out = & "$PSScriptRoot\serial.ps1" -Port $Port -Wait 20 -Cmd "base64 -d /tmp/push.b64 > $Remote && sha256sum $Remote | cut -c1-64"
if ($out -match $sha) { "pushed $Local -> $Remote (sha256 ok)" } else { "PUSH FAILED: checksum mismatch"; $out }
