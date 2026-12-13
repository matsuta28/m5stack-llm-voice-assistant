"""疎通確認: ping と、導入済みモデルの一覧を表示する。

  python3 tools/check_device.py [ホスト]
"""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from assistant.stackflow import StackFlow  # noqa: E402


def main():
    host = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"
    try:
        client = StackFlow(host)
    except OSError as e:
        sys.exit(f"{host}:10001 に接続できません: {e}")
    client.ping()
    print(f"ping OK ({host})")
    models = client.models()
    print(f"導入済みモデル: {len(models)} 件")
    for entry in sorted(models, key=lambda e: (e.get("type", ""), str(e.get("mode") or e.get("model")))):
        name = entry.get("mode") or entry.get("model")
        print(f"  [{entry.get('type', '?'):8}] {name}")
    client.close()


if __name__ == "__main__":
    main()
