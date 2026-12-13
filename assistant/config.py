"""設定の読み込み。

config.json(リポジトリに入っている例示用の値)を読み、同じ場所に
config.local.json があれば、その内容で上書きする。自分の環境の値
(PC のアドレスなど)は config.local.json に書く。Git には入らない。
"""

import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "config.json"


def _merge(base, override):
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value
    return base


def load(path=None):
    path = pathlib.Path(path) if path else DEFAULT_CONFIG
    cfg = json.loads(path.read_text(encoding="utf-8"))
    local = path.with_name(path.stem + ".local.json")
    if local.exists():
        _merge(cfg, json.loads(local.read_text(encoding="utf-8")))
    return cfg
