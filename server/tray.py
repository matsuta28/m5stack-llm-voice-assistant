"""PC のサーバーを、タスクトレイから始めたり止めたりする(Windows 用)。

  pythonw server\\tray.py            窓を出さずに常駐する
  pythonw server\\tray.py --distro 名前

アイコンの色: 緑 = 動作中、灰 = 停止中、黄 = 切り替え中か一部だけ動作中。
右クリックで、開始、停止(GPU を空ける)、完全に停止(WSL も止める)を選ぶ。
起動したときは、最後に選んだ状態が「開始」だったときだけサーバーを始める。

pystray と Pillow が要る: python -m pip install --user pystray pillow
中身は control.py。
"""

import argparse
import msvcrt
import sys
import threading
import time
from pathlib import Path

import pystray
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import control  # noqa: E402

TITLE = "音声アシスタントのサーバー"
BUSY = "busy"
COLORS = {
    control.ON: ((126, 190, 60), (200, 235, 140)),
    control.OFF: ((120, 120, 120), (175, 175, 175)),
    control.OFF_FULL: ((80, 80, 80), (130, 130, 130)),
    control.PARTIAL: ((225, 170, 30), (250, 220, 120)),
    BUSY: ((225, 170, 30), (250, 220, 120)),
}


def picture(state):
    """枝豆のさやを模した絵(豆 3 つ)を、状態の色で描く。"""
    body, bean = COLORS[state]
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((3, 16, 60, 48), radius=16, fill=body, outline=(40, 60, 20), width=3)
    for x in (18, 32, 46):
        draw.ellipse((x - 7, 25, x + 7, 39), fill=bean)
    return img


class Tray:
    def __init__(self, distro):
        self.server = control.Server(distro)
        self.state = BUSY
        self.text = "確認中"
        self.busy = False
        self.lock = threading.Lock()
        item = pystray.MenuItem
        self.icon = pystray.Icon("voice-assistant-server", picture(BUSY), TITLE, pystray.Menu(
            item(lambda _: self.text, None, enabled=False),
            pystray.Menu.SEPARATOR,
            item("開始", lambda: self.switch(self.server.start),
                 enabled=lambda _: not self.busy and self.state != control.ON),
            item("停止(GPU を空ける)", lambda: self.switch(self.server.stop),
                 enabled=lambda _: not self.busy and self.state in (control.ON, control.PARTIAL)),
            item("完全に停止(WSL も止める)", lambda: self.switch(lambda: self.server.stop(full=True)),
                 enabled=lambda _: not self.busy and self.state != control.OFF_FULL),
            pystray.Menu.SEPARATOR,
            item("終了(サーバーの状態は変えない)", lambda: self.icon.stop()),
        ))

    # --- 表示 ---------------------------------------------------------

    def show(self, state, text):
        self.state, self.text = state, text
        self.icon.icon = picture(state)
        self.icon.title = f"{TITLE}: {text}"[:120]   # Windows の上限は 127 文字
        self.icon.update_menu()

    def refresh(self):
        try:
            self.show(*control.describe(self.server))
        except Exception as e:  # WSL が応答しない、など。次の回でまた試す
            self.show(BUSY, f"状態が分かりません: {e}")

    # --- 切り替え(別スレッド) ---------------------------------------

    def switch(self, action):
        with self.lock:
            if self.busy:
                return
            self.busy = True
        threading.Thread(target=self._switch, args=(action,), daemon=True).start()

    def _switch(self, action):
        self.show(BUSY, "切り替え中…")
        try:
            action()
        except Exception as e:
            self.icon.notify(str(e), "サーバーを切り替えられません")
        finally:
            self.busy = False
            self.refresh()

    def _watch(self, icon):
        icon.visible = True
        if control.wanted() == control.ON:
            self.switch(self.server.start)   # 前回「開始」のままだったら、始め直す
        while True:
            if not self.busy:
                self.refresh()
            time.sleep(5)

    def run(self):
        self.icon.run(setup=lambda icon: threading.Thread(
            target=self._watch, args=(icon,), daemon=True).start())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--distro", default="Ubuntu")
    args = parser.parse_args()
    # 二重に起動しない。鍵にするファイルを開いたまま持ち続ける
    guard = open(control.HERE / ".tray.lock", "w")
    try:
        msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        return
    Tray(args.distro).run()


if __name__ == "__main__":
    main()
