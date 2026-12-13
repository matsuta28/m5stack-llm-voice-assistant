# 端末から PC のサーバー(Ollama 11434 / VOICEVOX 50021 / 音声認識 50022)に届くように、Windows 側の受信を許可する。
# 管理者の PowerShell で実行する。送信元は端末の IP アドレスだけに絞る。
#   .\server\open-firewall.ps1 -DeviceIp 192.168.0.20
#   .\server\open-firewall.ps1 -DeviceIp 192.168.0.20, 192.168.0.30   # 無線の中継を使うなら、重ねた M5Stack のアドレスも
#   .\server\open-firewall.ps1 -Remove        # 規則を消す
#
# WSL2 を「ミラーモード」(%USERPROFILE%\.wslconfig の networkingMode=mirrored)で使う前提。
param(
  [string[]]$DeviceIp,
  [switch]$Remove
)
$ErrorActionPreference = 'Stop'
$name = 'voice-assistant-server'
$ports = 11434, 50021, 50022
$wslVmId = '{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}'   # WSL の仮想マシンを指す固定値

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
  ).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) { throw '管理者として実行してください。' }

Get-NetFirewallRule -Name $name -ErrorAction SilentlyContinue | Remove-NetFirewallRule
Get-NetFirewallHyperVRule -Name $name -ErrorAction SilentlyContinue | Remove-NetFirewallHyperVRule
if ($Remove) { '規則を削除しました。'; return }

if (-not $DeviceIp) { throw '-DeviceIp に端末の IP アドレスを指定してください。' }

# Windows 本体のファイアウォール
New-NetFirewallRule -Name $name -DisplayName 'Voice assistant server (Ollama, VOICEVOX)' `
  -Direction Inbound -Action Allow -Protocol TCP -LocalPort $ports -RemoteAddress $DeviceIp | Out-Null
# WSL2(ミラーモード)宛ての通信を通す Hyper-V ファイアウォール
New-NetFirewallHyperVRule -Name $name -DisplayName 'Voice assistant server (Ollama, VOICEVOX)' `
  -Direction Inbound -Action Allow -VMCreatorId $wslVmId -Protocol TCP -LocalPorts $ports `
  -RemoteAddresses $DeviceIp | Out-Null

"許可しました: $($DeviceIp -join ', ') -> TCP $($ports -join ', ')"
