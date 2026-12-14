# タスクトレイのアプリ(tray.py)を使えるようにする。管理者でなくてよい。
#   .\server\install-tray.ps1                 # 部品を入れ、ショートカットを作り、起動する
#   .\server\install-tray.ps1 -Distro Ubuntu  # ディストリビューション名を指定
#   .\server\install-tray.ps1 -Remove         # ショートカットを消す(サーバーの状態は変えない)
#
# 作るもの: スタートアップ(ログオン時に起動)とスタートメニューのショートカット。
# 以前の自動起動タスク voice-assistant-wsl-keepalive があれば消す。
# (ログオンのたびに WSL を起こすので、「完全に停止」が次のログオンで元に戻ってしまうため)
param(
  [string]$Distro = 'Ubuntu',
  [switch]$Remove
)
$ErrorActionPreference = 'Stop'
$name = '音声アシスタントのサーバー.lnk'
$links = @(
  (Join-Path ([Environment]::GetFolderPath('Startup')) $name),
  (Join-Path ([Environment]::GetFolderPath('Programs')) $name)
)

Unregister-ScheduledTask -TaskName 'voice-assistant-wsl-keepalive' -Confirm:$false -ErrorAction SilentlyContinue

if ($Remove) {
  $links | Where-Object { Test-Path $_ } | Remove-Item
  'ショートカットを削除しました。動いているアプリは、トレイのメニューの「終了」で閉じてください。'
  return
}

$python = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $python -or $python -like '*WindowsApps*') {
  throw 'Python が見つかりません。python.org から Python 3 を入れてください。'
}
$pythonw = Join-Path (Split-Path $python) 'pythonw.exe'
if (-not (Test-Path $pythonw)) { throw "pythonw.exe が見つかりません: $pythonw" }

& $python -m pip install --user --quiet --disable-pip-version-check pystray pillow
if ($LASTEXITCODE -ne 0) { throw 'pystray と Pillow を導入できませんでした。' }

$script = Join-Path $PSScriptRoot 'tray.py'
$shell = New-Object -ComObject WScript.Shell
foreach ($path in $links) {
  $link = $shell.CreateShortcut($path)
  $link.TargetPath = $pythonw
  $link.Arguments = "`"$script`" --distro $Distro"
  $link.WorkingDirectory = $PSScriptRoot
  $link.Description = 'Voice assistant server (Ollama, VOICEVOX) on/off'
  $link.Save()
}

Start-Process -FilePath $links[1]
'登録しました。タスクトレイ(画面右下)に、さやの形のアイコンが出ます。'
'見えないときは、トレイの「^」を開いて、アイコンをタスクバーへドラッグしてください。'
