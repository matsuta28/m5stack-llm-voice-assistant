"""実機なしで動作を確かめるための StackFlow 模擬サーバー。

  python3 tools/mock_stackflow.py [ポート]

setup / inference / exit / ping / lsmode に実機と同じ形の JSON で応える。
whisper を setup すると、起動語検出と認識結果を 1 回だけ自動で流す。
"""

import json
import socketserver
import sys
import threading
import time

MODELS = [
    ("kws", "sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01"),
    ("vad", "silero-vad"),
    ("asr", "whisper-tiny"),
    ("llm", "qwen2.5-0.5B-prefill-20e"),
    ("tts", "melotts-ja-jp"),
]


class Handler(socketserver.StreamRequestHandler):
    def reply(self, req, work_id=None, obj="None", data="None", code=0, message=""):
        msg = {
            "created": int(time.time()),
            "data": data,
            "error": {"code": code, "message": message},
            "object": obj,
            "request_id": req.get("request_id", "0"),
            "work_id": work_id or req.get("work_id"),
        }
        with self.lock:
            self.wfile.write((json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8"))
            self.wfile.flush()

    def handle(self):
        self.lock = threading.Lock()
        self.units = {}
        next_id = 1000
        for raw in self.rfile:
            req = json.loads(raw.decode("utf-8"))
            work_id, action = req.get("work_id", ""), req.get("action")
            print("<-", json.dumps(req, ensure_ascii=False), flush=True)

            if work_id == "sys" and action == "ping":
                self.reply(req)
            elif work_id == "sys" and action == "lsmode":
                self.reply(req, obj="sys.lsmode",
                           data=[{"type": t, "mode": m} for t, m in MODELS])
            elif action == "setup" and work_id == "audio":
                self.reply(req, work_id="audio.1000")
            elif action == "setup":
                new_id = f"{work_id}.{next_id}"
                next_id += 1
                self.units[new_id] = req
                self.reply(req, work_id=new_id)
                if work_id == "whisper":
                    threading.Thread(target=self.fake_speech, daemon=True).start()
            elif action == "inference" and work_id.startswith("llm."):
                threading.Thread(target=self.fake_llm, args=(req,), daemon=True).start()
            elif action == "inference" and work_id.startswith("melotts."):
                pass  # 実機も enoutput=false なら何も返さない
            elif action == "exit" and work_id in self.units:
                del self.units[work_id]
                self.reply(req)
            else:
                self.reply(req, code=-7, message="unknown operation")

    def unit(self, prefix):
        return next((w for w in self.units if w.startswith(prefix + ".")), None)

    def fake_speech(self):
        time.sleep(1.5)
        setup_req = {"request_id": "0"}
        if self.unit("kws"):
            self.reply(setup_req, work_id=self.unit("kws"), obj="kws.bool", data=True)
        time.sleep(0.5)
        if self.unit("whisper"):
            self.reply(setup_req, work_id=self.unit("whisper"), obj="asr.utf-8",
                       data="日本で一番高い山は?")

    def fake_llm(self, req):
        chunks = ["富士山", "です。", "標高は", "3776メートル", "です。"]
        for i, chunk in enumerate(chunks):
            time.sleep(0.1)
            self.reply(req, obj="llm.utf-8.stream",
                       data={"delta": chunk, "index": i, "finish": False})
        self.reply(req, obj="llm.utf-8.stream",
                   data={"delta": "", "index": len(chunks), "finish": True})


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 10001
    print(f"mock StackFlow listening on 127.0.0.1:{port}", flush=True)
    Server(("127.0.0.1", port), Handler).serve_forever()
