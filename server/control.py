"""PC のサーバー(WSL2 の中の Docker コンテナ)を、Windows から始めたり止めたりする。

  python server/control.py status       いまの状態
  python server/control.py on           始める
  python server/control.py off          コンテナを止める(GPU が空く。WSL は残るので再開が速い)
  python server/control.py off --full   WSL ごと止める(PC のメモリも空く)

タスクトレイのアプリ(tray.py)も、ここの関数を呼ぶ。標準ライブラリだけで動く。

WSL2 は、使っているプロセスが無くなると自動で止まり、中のコンテナも止まる。
そこで「始める」ときは、何もしないプロセス(sleep infinity)を 1 つ動かし続ける。
"""

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATE_FILE = HERE / ".state.json"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
NEW_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)

ON, OFF, OFF_FULL, PARTIAL = "on", "off", "off-full", "partial"
LABELS = {
    ON: "動作中",
    OFF: "停止中(GPU は空き)",
    OFF_FULL: "停止中(WSL も停止)",
    PARTIAL: "一部だけ動作中",
}


class ControlError(Exception):
    pass


def _wsl_path(path):
    """C:\\a\\b を、WSL から見た /mnt/c/a/b にする。"""
    path = Path(path).resolve()
    drive = path.drive.rstrip(":").lower()
    if len(drive) != 1:
        raise ControlError(f"WSL から見えない場所です: {path}")
    return f"/mnt/{drive}/" + "/".join(path.parts[1:])


class Server:
    def __init__(self, distro="Ubuntu"):
        self.distro = distro
        self.compose = _wsl_path(HERE / "docker-compose.yml")

    # --- WSL ----------------------------------------------------------

    def wsl_running(self):
        """ディストリビューションが動いているか。調べるだけで、WSL を起こさない。"""
        out = subprocess.run(["wsl.exe", "--list", "--running", "--quiet"],
                             capture_output=True, creationflags=NO_WINDOW, timeout=20).stdout
        names = out.decode("utf-16-le", "replace").replace("\ufeff", "").split()
        return self.distro in names

    def _sh(self, script, timeout=60):
        """WSL の中で、root としてシェルの 1 行を実行する(WSL が止まっていれば起きる)。"""
        try:
            return subprocess.run(
                ["wsl.exe", "-d", self.distro, "-u", "root", "--", "sh", "-c", script],
                capture_output=True, creationflags=NO_WINDOW, timeout=timeout,
                text=True, encoding="utf-8", errors="replace")
        except subprocess.TimeoutExpired as e:
            raise ControlError(f"WSL の応答がありません({timeout} 秒)") from e

    def _docker(self, args, timeout=120):
        return self._sh(f"docker compose -f '{self.compose}' {args}", timeout)

    def _keep_awake(self):
        """WSL が自動で止まらないよう、何もしないプロセスを 1 つ動かしておく。"""
        if self._sh("pgrep -f '^sleep infinity$' >/dev/null").returncode == 0:
            return
        subprocess.Popen(
            ["wsl.exe", "-d", self.distro, "--exec", "sleep", "infinity"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=NO_WINDOW | NEW_GROUP, close_fds=True)

    # --- 状態 ---------------------------------------------------------

    def status(self):
        """(状態, 動いているコンテナの数, コンテナの数) を返す。"""
        if not self.wsl_running():
            return OFF_FULL, 0, 0
        counts = self._sh(
            f"docker compose -f '{self.compose}' ps -q --status running 2>/dev/null | wc -l; "
            f"docker compose -f '{self.compose}' ps -aq 2>/dev/null | wc -l", timeout=30)
        try:
            running, total = (int(n) for n in counts.stdout.split()[:2])
        except ValueError:
            running, total = 0, 0
        if running == 0:
            return OFF, 0, total
        return (ON if running == total else PARTIAL), running, total

    # --- 切り替え -----------------------------------------------------

    def start(self):
        self._sh("true")          # WSL を起こす
        self._keep_awake()
        deadline = time.monotonic() + 60
        while self._sh("docker info >/dev/null 2>&1", timeout=30).returncode != 0:
            if time.monotonic() > deadline:
                raise ControlError("Docker が起動しません")
            time.sleep(2)
        done = self._docker("up -d", timeout=300)
        if done.returncode != 0:
            raise ControlError("コンテナを起動できません: " + done.stderr.strip()[-300:])
        save_wanted(ON)

    def stop(self, full=False):
        if self.wsl_running():
            done = self._docker("stop", timeout=120)
            if done.returncode != 0 and not full:
                raise ControlError("コンテナを止められません: " + done.stderr.strip()[-300:])
            if full:
                # このディストリビューションだけを止める(ほかの WSL には触らない)
                subprocess.run(["wsl.exe", "--terminate", self.distro],
                               capture_output=True, creationflags=NO_WINDOW, timeout=60)
        save_wanted(OFF_FULL if full else OFF)


def wanted():
    """最後に選んだ状態。記録が無ければ None。"""
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8")).get("wanted")
    except (OSError, ValueError):
        return None


def save_wanted(state):
    STATE_FILE.write_text(json.dumps({"wanted": state}), encoding="utf-8")


def gpu_memory():
    """GPU メモリの (使用量, 全体) を MiB で返す。調べられなければ None。"""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run(
            [exe, "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, creationflags=NO_WINDOW, timeout=10).stdout
        used, total = (int(n) for n in out.splitlines()[0].split(","))
        return used, total
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None


def describe(server):
    state, running, total = server.status()
    text = LABELS[state]
    if state == PARTIAL:
        text += f"({running}/{total})"
    gpu = gpu_memory()
    if gpu:
        text += f"、GPU メモリ {gpu[0] / 1024:.1f} / {gpu[1] / 1024:.1f} GB"
    return state, text


def main():
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="PC のサーバーを始める・止める")
    parser.add_argument("command", choices=["status", "on", "off"])
    parser.add_argument("--full", action="store_true", help="off のとき、WSL ごと止める")
    parser.add_argument("--distro", default="Ubuntu")
    args = parser.parse_args()
    server = Server(args.distro)
    try:
        if args.command == "on":
            server.start()
        elif args.command == "off":
            server.stop(full=args.full)
        print(describe(server)[1])
    except ControlError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
