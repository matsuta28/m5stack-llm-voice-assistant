"""PC への HTTP 通信。有線 LAN で直接届けばそれを使い、届かなければ中継(relay.py)を使う。

標準ライブラリの http.client に、接続の張り方だけ差し替えて使わせる。
"""

import http.client
import socket
import time
import urllib.parse

DIRECT_RETRY = 60.0  # 直接届かなかったら、この秒数は中継だけを使う


class _Connection(http.client.HTTPConnection):
    def __init__(self, host, port, timeout, opener):
        super().__init__(host, port, timeout=timeout)
        self._opener = opener

    def connect(self):
        self.sock = self._opener(self.host, self.port, self.timeout)


class Response:
    """応答。read() で全部読むか、for で 1 行ずつ読む。読み終えたら接続を閉じる。"""

    def __init__(self, conn, resp):
        self._conn = conn
        self._resp = resp
        self.status = resp.status

    def read(self):
        try:
            return self._resp.read()
        except http.client.HTTPException as e:
            raise OSError(f"応答を読めません: {e}") from e
        finally:
            self.close()

    def __iter__(self):
        try:
            for line in self._resp:
                yield line
        except http.client.HTTPException as e:
            raise OSError(f"応答を読めません: {e}") from e
        finally:
            self.close()

    def close(self):
        try:
            self._resp.close()
        finally:
            self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class Http:
    def __init__(self, relay=None):
        self.relay = relay
        self.via_relay = False        # 直近の通信が中継経由だったか
        self._direct_bad_until = 0.0

    def _open(self, host, port, timeout):
        relay = self.relay
        if relay is None or not relay.ready():
            self.via_relay = False
            return socket.create_connection((host, port), timeout)
        if time.monotonic() >= self._direct_bad_until:
            try:
                sock = socket.create_connection((host, port), min(timeout, 1.5))
                sock.settimeout(timeout)
                self.via_relay = False
                return sock
            except OSError:
                self._direct_bad_until = time.monotonic() + DIRECT_RETRY
        self.via_relay = True
        return relay.connect(host, port, timeout)

    def request(self, method, url, data=None, headers=None, timeout=30):
        """要求を送り、Response を返す。繋がらない、または 400 以上なら OSError。"""
        parts = urllib.parse.urlsplit(url)
        path = (parts.path or "/") + ("?" + parts.query if parts.query else "")
        headers = dict(headers or {})
        headers["Connection"] = "close"
        conn = _Connection(parts.hostname, parts.port or 80, timeout, self._open)
        try:
            conn.request(method, path, body=data, headers=headers)
            resp = conn.getresponse()
        except http.client.HTTPException as e:
            conn.close()
            raise OSError(f"HTTP の通信に失敗: {e}") from e
        except BaseException:
            conn.close()
            raise
        if resp.status >= 400:
            conn.close()
            raise OSError(f"HTTP {resp.status} {resp.reason}")
        return Response(conn, resp)
