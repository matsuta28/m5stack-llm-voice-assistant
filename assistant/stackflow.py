"""StackFlow の TCP JSON API クライアント(標準ライブラリのみ)。

StackFlow は 1 行 1 JSON でやり取りする。応答は request_id で突き合わせ、
それ以外の行(起動語検出、認識結果、LLM のストリームなど)はイベントとして溜める。
"""

import collections
import itertools
import json
import socket
import time


class StackFlowError(RuntimeError):
    def __init__(self, code, message, request=None):
        super().__init__(f"StackFlow error {code}: {message} (request={request})")
        self.code = code
        self.message = message


class StackFlow:
    def __init__(self, host="127.0.0.1", port=10001, timeout=60.0):
        self.host = host
        self.port = port
        self.timeout = timeout
        self._ids = itertools.count(1)
        self._events = collections.deque()
        self._buf = b""
        self._sock = None
        self.connect()

    # --- 接続 ---------------------------------------------------------

    def connect(self):
        self.close()
        self._sock = socket.create_connection((self.host, self.port), timeout=10)
        self._buf = b""

    def close(self):
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    # --- 送受信 -------------------------------------------------------

    def send(self, work_id, action, object=None, data=None):
        """要求を送り、request_id を返す(応答は待たない)。"""
        request_id = str(next(self._ids))
        msg = {"request_id": request_id, "work_id": work_id, "action": action}
        if object is not None:
            msg["object"] = object
        if data is not None:
            msg["data"] = data
        line = json.dumps(msg, ensure_ascii=False) + "\n"
        self._sock.sendall(line.encode("utf-8"))
        return request_id

    def _read_message(self, deadline):
        """1 行読んで dict を返す。deadline を過ぎたら None。"""
        while b"\n" not in self._buf:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            self._sock.settimeout(remaining)
            try:
                chunk = self._sock.recv(65536)
            except socket.timeout:
                return None
            if not chunk:
                raise ConnectionError("StackFlow との接続が切れました")
            self._buf += chunk
        line, self._buf = self._buf.split(b"\n", 1)
        line = line.strip()
        if not line:
            return self._read_message(deadline)
        return json.loads(line.decode("utf-8"))

    def request(self, work_id, action, object=None, data=None, timeout=None):
        """要求を送り、同じ request_id の最初の応答を返す。エラーなら例外。"""
        request_id = self.send(work_id, action, object, data)
        deadline = time.monotonic() + (timeout or self.timeout)
        while True:
            msg = self._read_message(deadline)
            if msg is None:
                raise TimeoutError(f"{work_id}.{action} の応答がありません")
            if msg.get("request_id") == request_id:
                error = msg.get("error") or {}
                if error.get("code", 0) != 0:
                    raise StackFlowError(
                        error.get("code"), error.get("message"), f"{work_id}.{action}"
                    )
                return msg
            self._events.append(msg)

    def next_event(self, timeout=1.0):
        """要求への応答以外のメッセージを 1 件返す。無ければ None。"""
        if self._events:
            return self._events.popleft()
        return self._read_message(time.monotonic() + timeout)

    # --- よく使う操作 -------------------------------------------------

    def ping(self):
        return self.request("sys", "ping", timeout=10)

    def models(self):
        """導入済みモデルの一覧(lsmode)。"""
        data = self.request("sys", "lsmode", timeout=10).get("data")
        return data if isinstance(data, list) else []

    def setup(self, unit, data):
        """ユニットを作り、割り当てられた work_id(例: llm.1003)を返す。"""
        return self.request(unit, "setup", f"{unit}.setup", data)["work_id"]

    def exit(self, work_id):
        try:
            self.request(work_id, "exit", timeout=10)
        except (StackFlowError, TimeoutError, OSError):
            pass

    def reset(self, wait=60.0):
        """StackFlow 全体を再起動し、戻ってくるまで待つ。"""
        self.send("sys", "reset")
        deadline = time.monotonic() + wait
        try:
            while True:
                msg = self._read_message(deadline)
                if msg is None:
                    break
                if (msg.get("error") or {}).get("message") == "reset over":
                    self._events.clear()
                    return
        except (ConnectionError, OSError):
            pass
        # 接続が切れた、または完了通知が来なかった場合は繋ぎ直して確かめる
        while time.monotonic() < deadline:
            try:
                self.connect()
                self.ping()
                self._events.clear()
                return
            except (OSError, TimeoutError, StackFlowError):
                time.sleep(2)
        raise TimeoutError("reset 後に StackFlow が戻ってきません")
