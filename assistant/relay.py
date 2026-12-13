"""重ねた M5Stack 本体の Wi-Fi を借りて、PC と TCP で通信する(有線 LAN が無いとき用)。

Module LLM には Wi-Fi が無いので、本体(ESP32)に TCP 接続を代わりに張ってもらい、
中身を UART で運ぶ。本体は中身を解釈せず、右から左へ流すだけ。

  Module LLM → 本体(ipc:///tmp/llm/5556.sock に書くと UART に出る)
    {"relay":{"op":"hello","to":"kws.1000","baud":2000000}}   UART の速度を上げる合図
    {"relay":{"op":"ping","to":"kws.1000"}}                   生存確認(3 秒ごと)
    {"relay":{"op":"open","id":3,"host":"192.168.0.10","port":50022}}
    {"relay":{"op":"data","id":3,"len":2048}} の直後に、生のデータ 2048 バイト
    {"relay":{"op":"close","id":3}}

  本体 → Module LLM(ボタンと同じく、kws ユニット宛ての JSON を横から読む)
    object: relay.status  data: "wifi=1 ip=192.168.0.30 rssi=-48 heap=91234 low=80000 baud=2000000 why=8"
                          (why は、直近に Wi-Fi が切れた理由の番号)
            relay.open    request_id: 接続番号  data: "ok" / "fail"
            relay.data    request_id: 接続番号  data: base64
            relay.ack     request_id: 接続番号  data: 本体が Wi-Fi へ書き終えた累計バイト数
            relay.close   request_id: 接続番号

UART は標準の 115200bps では音声を運ぶには遅いので、StackFlow の sys.uartsetup で
速度を上げる。どちらかが再起動して速度が食い違ったら、双方 115200 に戻ってやり直す。

公開 API ではなく StackFlow のソースから読み取った仕様に頼っている。端末上でのみ動く。
"""

import base64
import glob
import io
import itertools
import json
import os
import queue
import socket
import threading
import time

UART_SOCKET = "/tmp/llm/5556.sock"
INBOX_SOCKETS = "/tmp/llm/*.sock.kws.inference_url"
CHUNK = 2048      # 1 回に本体へ送る量
WINDOW = 16384    # 本体が Wi-Fi へ書き終える前に、先に送っておいてよい量
STATUS_TIMEOUT = 10.0


class _Conn:
    def __init__(self, number):
        self.id = number
        self.inbox = queue.Queue()      # 受け取ったデータ。None は相手が閉じた合図
        self.opened = threading.Event()
        self.ok = False
        self.sent = 0
        self.acked = 0
        self.ack = threading.Condition()
        self.closed = False


class RelaySocket:
    """http.client が使う範囲だけを備えた、ソケットの代わり。

    本物のソケットと同じく、makefile() で作った読み口が残っている間は、
    close() しても接続を切らない(http.client は応答を読む前に close() を呼ぶ)。
    """

    def __init__(self, relay, conn, timeout):
        self._relay = relay
        self._conn = conn
        self._readers = 0
        self._closed = False
        self.timeout = timeout

    def settimeout(self, timeout):
        self.timeout = timeout

    def sendall(self, data):
        self._relay._send(self._conn, bytes(data))

    def makefile(self, mode="rb", *args, **kwargs):
        self._readers += 1
        return io.BufferedReader(_Reader(self), 8192)

    def close(self):
        self._closed = True
        self._release()

    def _reader_closed(self):
        self._readers -= 1
        self._release()

    def _release(self):
        if self._closed and self._readers <= 0:
            self._relay._close(self._conn)


class _Reader(io.RawIOBase):
    def __init__(self, sock):
        self._sock = sock
        self._rest = b""
        self._eof = False

    def readable(self):
        return True

    def readinto(self, buffer):
        while not self._rest and not self._eof:
            try:
                chunk = self._sock._conn.inbox.get(timeout=self._sock.timeout)
            except queue.Empty:
                raise socket.timeout("中継の応答がありません")
            if chunk is None:
                self._eof = True
            else:
                self._rest = chunk
        n = min(len(buffer), len(self._rest))
        buffer[:n] = self._rest[:n]
        self._rest = self._rest[n:]
        return n

    def close(self):
        if not self.closed:
            super().close()
            self._sock._reader_closed()


class Relay:
    def __init__(self, cfg):
        import zmq  # 端末にしか無いので、ここで読み込む
        self._zmq = zmq
        self.baud = int(cfg.get("baud", 2000000))
        self.target = None
        self.on_ready = None   # 本体が Wi-Fi に繋がったときに呼ぶ関数
        self.wifi = None   # まだ本体から状態が届いていない
        self.ip = None
        self._status_at = 0.0
        self._ids = itertools.count(1)
        self._conns = {}
        self._lock = threading.Lock()   # 送信ソケットと _conns を守る
        self._push = zmq.Context.instance().socket(zmq.PUSH)
        self._push.setsockopt(zmq.LINGER, 0)
        self._push.setsockopt(zmq.SNDTIMEO, 2000)
        self._push.connect("ipc://" + UART_SOCKET)

    @classmethod
    def create(cls, cfg):
        """設定で有効、かつ使える環境(端末上)なら Relay を、そうでなければ None を返す。"""
        if not cfg.get("enabled") or not os.path.exists(UART_SOCKET):
            return None
        try:
            return cls(cfg)
        except Exception:  # zmq が無い、など
            return None

    def start(self, target):
        """ユニットを組み立て終えてから呼ぶ。target は kws の work_id。"""
        self.target = target
        threading.Thread(target=self._receive, daemon=True).start()
        threading.Thread(target=self._keep_link, daemon=True).start()

    def ready(self):
        """本体と話せていて、本体が Wi-Fi に繋がっているか。"""
        return bool(self.wifi) and time.monotonic() - self._status_at < STATUS_TIMEOUT

    # --- 接続 ---------------------------------------------------------

    def connect(self, host, port, timeout=10.0):
        if not self.ready():
            raise OSError("中継(本体の Wi-Fi)が使えません")
        conn = _Conn(next(self._ids))
        with self._lock:
            self._conns[conn.id] = conn
        self._control({"op": "open", "id": conn.id, "host": host, "port": int(port)})
        if not conn.opened.wait(min(timeout, 8.0)) or not conn.ok:
            self._close(conn)
            raise OSError(f"中継で {host}:{port} に繋がりません")
        return RelaySocket(self, conn, timeout)

    def _control(self, body):
        with self._lock:
            self._push.send((json.dumps({"relay": body}) + "\n").encode("utf-8"))

    def _send(self, conn, data):
        for at in range(0, len(data), CHUNK):
            chunk = data[at:at + CHUNK]
            with conn.ack:
                # 本体の受信バッファをあふれさせないよう、書き終えた報告を待ちながら送る
                if not conn.ack.wait_for(
                        lambda: conn.closed or conn.sent - conn.acked <= WINDOW - CHUNK, timeout=10.0):
                    raise OSError("中継が進みません")
                if conn.closed:
                    raise OSError("中継の接続が閉じられました")
                conn.sent += len(chunk)
            header = json.dumps({"relay": {"op": "data", "id": conn.id, "len": len(chunk)}})
            with self._lock:
                # 見出しと中身は 1 通にまとめる(顔のメッセージが間に挟まらないように)
                self._push.send(header.encode("utf-8") + chunk)

    def _close(self, conn):
        with self._lock:
            known = self._conns.pop(conn.id, None)
        if known is not None:
            self._finish(conn)
            try:
                self._control({"op": "close", "id": conn.id})
            except Exception:
                pass

    @staticmethod
    def _finish(conn):
        with conn.ack:
            conn.closed = True
            conn.ack.notify_all()
        conn.opened.set()
        conn.inbox.put(None)

    # --- 受信(別スレッド) -------------------------------------------

    def _receive(self):
        zmq = self._zmq
        sub = zmq.Context.instance().socket(zmq.SUB)
        sub.setsockopt(zmq.SUBSCRIBE, b"")
        for path in glob.glob(INBOX_SOCKETS):
            sub.connect("ipc://" + path)
        while True:
            try:
                msg = json.loads(sub.recv().decode("utf-8", "replace"))
            except ValueError:
                continue
            kind = msg.get("object", "")
            if not kind.startswith("relay."):
                continue
            data = msg.get("data", "")
            if kind == "relay.status":
                self._on_status(str(data))
                continue
            try:
                conn = self._conns.get(int(msg.get("request_id")))
            except (TypeError, ValueError):
                continue
            if conn is None:
                continue
            if kind == "relay.open":
                conn.ok = data == "ok"
                conn.opened.set()
            elif kind == "relay.data":
                try:
                    conn.inbox.put(base64.b64decode(data))
                except ValueError:
                    pass
            elif kind == "relay.ack":
                with conn.ack:
                    conn.acked = int(data)
                    conn.ack.notify_all()
            elif kind == "relay.close":
                self._finish(conn)

    def _on_status(self, text):
        fields = dict(part.split("=", 1) for part in text.split() if "=" in part)
        wifi = fields.get("wifi") == "1"
        ip = fields.get("ip") if wifi else None
        if (wifi, ip) != (self.wifi, self.ip):
            if wifi:
                print(f"(中継: 本体が Wi-Fi に繋がりました。本体のアドレスは {ip}、"
                      f"電波 {fields.get('rssi')} dBm、UART {fields.get('baud')} bps)", flush=True)
            else:
                print(f"(中継: 本体と通信できていますが、本体が Wi-Fi に繋がっていません。"
                      f"UART {fields.get('baud')} bps、空きメモリ {fields.get('heap')} バイト)", flush=True)
        came_up = wifi and not self.wifi
        self.wifi, self.ip = wifi, ip
        self._status_at = time.monotonic()
        if came_up and self.on_ready:
            threading.Thread(target=self.on_ready, daemon=True).start()

    # --- UART の速度合わせ(別スレッド) -------------------------------

    def _keep_link(self):
        while True:
            try:
                if time.monotonic() - self._status_at > STATUS_TIMEOUT:
                    self._resync()
                else:
                    self._control({"op": "ping", "to": self.target})
            except Exception:
                pass
            time.sleep(3.0)

    def _resync(self):
        """双方 115200 から始めて、本体に合図してから速度を上げる。"""
        if self.baud != 115200:
            self._uartsetup(115200)
        self._control({"op": "hello", "to": self.target, "baud": self.baud})
        time.sleep(0.4)
        if self.baud != 115200:
            self._uartsetup(self.baud)
        self._control({"op": "ping", "to": self.target})
        # 本体が古い速度のまま待っている場合に備え、戻ってくるまで少し待つ
        deadline = time.monotonic() + 7.0
        while time.monotonic() < deadline and time.monotonic() - self._status_at > STATUS_TIMEOUT:
            time.sleep(0.5)

    @staticmethod
    def _uartsetup(baud):
        request = {"request_id": "relay", "work_id": "sys", "action": "uartsetup",
                   "object": "sys.uartsetup",
                   "data": {"baud": baud, "data_bits": 8, "stop_bits": 1, "parity": 110}}
        with socket.create_connection(("127.0.0.1", 10001), timeout=3) as sock:
            sock.sendall((json.dumps(request) + "\n").encode("utf-8"))
            sock.settimeout(1.0)
            try:
                sock.recv(4096)
            except socket.timeout:
                pass
        time.sleep(0.6)  # StackFlow が UART を開き直すのを待つ
