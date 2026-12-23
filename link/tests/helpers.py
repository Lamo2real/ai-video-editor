import json
import threading
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def segment(i, start=1.0, length=1.7, **more):
    return {"id": f"s{i}", "clipId": "c1", "in": start, "out": start + length, "transition": "cut",
            "zoom": {"from": 1.0, "to": 1.12, "x": 0.5, "y": 0.4}, "sfx": None, **more}


def word(text, start, end, emphasis=False):
    return {"text": text, "start": start, "end": end, "emphasis": emphasis}


def job(segments, captions=(), ops=(), **more):
    return {"id": "job1", "projectId": "p1", "title": "My / video", "ops": list(ops),
            "edl": {"version": 1, "width": 1080, "height": 1920, "fps": 30, "segments": segments,
                    "captions": list(captions), "audio": {}},
            "clips": [{"id": "c1", "filename": "a.mov", "ext": "mov", "url": "", "width": 1920, "height": 1080,
                       "duration": 60, "hasAudio": True, "audioUrl": None}],
            "voiceover": None, "upload": {"url": "", "contentType": "video/mp4"}, **more}


def wav(path, seconds):
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1), f.setsampwidth(2), f.setframerate(8000)
        f.writeframes(b"\0\0" * int(8000 * seconds))
    return path


class CloudServer:
    """The cloud's side of docs/RESOLVE.md, on this computer."""

    def __init__(self, tmp_path):
        self.jobs, self.calls, self.files, self.uploads = [], [], {}, []
        self.token, self.code = "secret-token", "ABCD2345"
        self.cancel_at = None  # a step name
        self.broken = 0        # answer this many requests with 503
        self.cut = set()       # downloads that break off once
        self.finished = threading.Event()
        cloud = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def reply(self, status, body):
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                if self.path in cloud.cut:
                    cloud.cut.remove(self.path)
                    data = data[:len(data) // 2]
                    self.close_connection = True
                self.wfile.write(data)

            def body(self):
                return self.rfile.read(int(self.headers["Content-Length"]))

            def do_GET(self):
                assert "Authorization" not in self.headers
                self.reply(200, cloud.files[self.path])

            def do_PUT(self):
                cloud.uploads.append((self.path, self.headers["Content-Type"], self.body()))
                self.reply(200, b"")

            def do_POST(self):
                body = json.loads(self.body())
                self.reply(*cloud.answer(self.path, body, self.headers.get("Authorization")))

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_port}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.files["/c1.mov?sig=hidden"] = b"clip" * 1000
        for name, seconds in (("/c1.wav", 60), ("/vo.wav", 3)):
            self.files[name] = wav(tmp_path / name[1:], seconds).read_bytes()

    def add(self, data):
        data["clips"][0]["url"] = self.url + "/c1.mov?sig=hidden"
        data["upload"]["url"] = self.url + "/out.mp4?sig=hidden"
        self.jobs.append(data)

    def answer(self, path, body, auth):
        path = path[len("/api/link/"):]
        self.calls.append((path, body))
        if self.broken:
            self.broken -= 1
            return 503, {"error": "down"}
        if path == "pair":
            return (200, {"token": self.token}) if body["code"] == self.code else (400, {"error": "Wrong code."})
        if auth != f"Bearer {self.token}":
            return 401, {"error": "Unknown token."}
        if path == "next":
            return 200, {"job": self.jobs.pop(0) if self.jobs else None, "pollSeconds": 0.05}
        if path.endswith("/progress"):
            return 200, {"cancelled": body["step"] == self.cancel_at}
        self.finished.set()
        return 200, {"ok": True}

    def named(self, end):
        return [b for p, b in self.calls if p.endswith(end)]

    def close(self):
        self.http.shutdown()
        self.http.server_close()
