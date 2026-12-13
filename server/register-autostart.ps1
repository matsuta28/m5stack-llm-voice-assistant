# Windows にログオンしたとき、WSL2 を起動して動かし続けるタスクを登録する。
#   .\server\register-autostart.ps1                 # 登録して、すぐ開始する
#   .\server\register-autostart.ps1 -Distro Ubuntu  # ディストリビューション名を指定
#   .\server\register-autostart.ps1 -Remove         # 登録を消す
#
# WSL2 は、使っているプロセスが無くなると自動で停止し、中の Docker コンテナも止まる。
# このタスクは「何もしないプロセス」を 1 つ動かし続けて、それを防ぐ。
# Docker は WSL 内の systemd が起動し、コンテナは restart: unless-stopped で立ち上がる。
param(
  [string]$Distro = 'Ubuntu',
  [switch]$Remove
)
$ErrorActionPreference = 'Stop'
$name = 'voice-assistant-wsl-keepalive'

Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue
if ($Remove) { '登録を削除しました。'; return }

# conhost --headless で、ウィンドウを出さずに実行する
$action = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\conhost.exe" `
  -Argument "--headless $env:SystemRoot\System32\wsl.exe -d $Distro --exec sleep infinity"
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
  -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)

Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings `
  -Description 'Keep WSL2 running so the voice assistant server (Ollama, VOICEVOX) stays up.' | Out-Null
Start-ScheduledTask -TaskName $name
"登録しました: $name(ログオン時に $Distro を起動)"
