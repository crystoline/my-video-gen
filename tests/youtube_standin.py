"""A stand-in for YouTube's upload address, on this computer only (TASK-144). It takes a video in pieces as YouTube
does: an upload is begun with the video's details and answered with its address; each piece comes with its
Content-Range and is answered with 308 and the Range the stand-in has, the last one with the video's id; and it
can be asked how far an upload is. It can be told to break as a connection does. The Google library talks to it
unchanged (StandIn.youtube), so the app's own upload code is what runs, and nothing leaves the computer."""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

PIECE = 256 * 1024   # what YouTube keeps of a piece that broke off: whole multiples of this


class StandIn:
    def __init__(self):
        self.uploads: dict[str, dict] = {}   # address -> {"body", "total", "data", "video"}
        self.videos: list[dict] = []         # each video made: {"id", "body", "bytes", "sha256"}
        self.begun = 0                       # how many uploads were begun
        self.pieces: list[tuple[int, int]] = []   # (its first byte, its length) of every piece taken whole
        self.asked = 0                       # how often it was asked how far an upload is
        self.extras: list[tuple[str, str]] = []   # ("thumbnail" or "captions", the video's id)
        # What happens to the coming piece requests, one entry each (none left: the piece is taken):
        #   "cut"   the connection breaks: whole PIECEs of the piece's first half are kept, and no answer comes
        #   "lost"  the piece is taken (and the video made, when it is the last), but the answer never comes
        #   "gone"  as "lost", and the upload is unknown from then on (404), as one YouTube no longer keeps
        #   "down"  the connection breaks and stays broken: this request and the `outage` requests after it are cut
        #           off (every later one, unless `outage` says how many), until `down` is set to 0 again
        #   503     that answer, and nothing of the piece is kept
        # The library sends a request once more by itself when no answer came to its first try (a connection gone
        # stale looks like that), so one "cut" or "lost" is followed by the same piece again, which takes the
        # next entry: two in a row are what the app itself sees as a break.
        self.plan: list = []
        self.down = 0            # this many coming requests of any kind are cut off before they are read
        self.outage = 10 ** 9    # how many requests a "down" in the plan cuts off after its own
        self.refuse = None       # (status, reason): the answer to a request that begins an upload
        self.delay = 0.0         # seconds a piece takes to arrive (0 in a test; an upload that is watched is slower)
        self.lock = threading.Lock()
        standin = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):   # (quiet)
                pass

            def answer(self, status: int, data=None, headers: dict | None = None) -> None:
                body = b"" if data is None else json.dumps(data).encode("utf-8")
                self.send_response(status)
                for name, value in (headers or {}).items():
                    self.send_header(name, value)
                self.send_header("Content-Type", "application/json; charset=UTF-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def cut(self) -> None:   # the connection breaks: nothing is answered
                self.close_connection = True

            def is_down(self) -> bool:
                with standin.lock:
                    if standin.down > 0:
                        standin.down -= 1
                        return True
                return False

            def do_POST(self):
                if self.is_down():
                    return self.cut()
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                url = urlsplit(self.path)
                query = parse_qs(url.query)
                if url.path == "/upload/youtube/v3/videos" and query.get("uploadType") == ["resumable"]:
                    if standin.refuse:
                        status, reason = standin.refuse
                        return self.answer(status, {"error": {"code": status, "message": reason, "errors": [{"reason": reason}]}})
                    address = uuid.uuid4().hex
                    with standin.lock:
                        standin.begun += 1
                        standin.uploads[address] = {"body": json.loads(body or b"{}"), "data": bytearray(), "video": None,
                                                    "total": int(self.headers.get("X-Upload-Content-Length") or 0)}
                    return self.answer(200, None, {"Location": f"{standin.url}upload/{address}"})
                if url.path == "/upload/youtube/v3/thumbnails/set":
                    standin.extras.append(("thumbnail", (query.get("videoId") or ["?"])[0]))
                    return self.answer(200, {})
                if url.path == "/upload/youtube/v3/captions":
                    found = re.search(rb'"videoId":\s*"([^"]+)"', body)
                    standin.extras.append(("captions", found.group(1).decode() if found else "?"))
                    return self.answer(200, {})
                self.answer(404, {"error": {"code": 404, "message": f"The stand-in has no {url.path}"}})

            def do_PUT(self):
                if self.is_down():
                    return self.cut()
                length = int(self.headers.get("Content-Length") or 0)
                asked = self.headers.get("Content-Range") or ""
                found = re.fullmatch(r"/upload/(\w+)", urlsplit(self.path).path)
                upload = standin.uploads.get(found.group(1)) if found else None
                gone = {"error": {"code": 404, "message": "The upload was not found"}}
                if asked.startswith("bytes */"):   # how far is it?
                    self.rfile.read(length)
                    standin.asked += 1
                    return self.answer(404, gone) if upload is None else self.state(upload)
                piece = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", asked)
                with standin.lock:
                    what = standin.plan.pop(0) if standin.plan else None
                if upload is None or not piece:
                    self.rfile.read(length)
                    return self.answer(404, gone) if upload is None else self.answer(400, {"error": {"code": 400, "message": "No Content-Range"}})
                first, total = int(piece.group(1)), int(piece.group(3))
                if standin.delay:
                    time.sleep(standin.delay)
                if what == "down":
                    standin.down = standin.outage
                    return self.cut()
                data = self.rfile.read(length)
                if what == "cut":
                    if first == len(upload["data"]):
                        upload["data"] += data[:length // 2 // PIECE * PIECE]
                    return self.cut()
                if isinstance(what, int):
                    return self.answer(what, {"error": {"code": what, "message": "Backend error"}})
                if first != len(upload["data"]):
                    return self.answer(400, {"error": {"code": 400, "message": f"The stand-in has {len(upload['data'])} bytes, and this piece begins at {first}"}})
                upload["data"] += data
                standin.pieces.append((first, len(data)))
                if len(upload["data"]) >= total:
                    with standin.lock:
                        upload["video"] = f"standin{len(standin.videos) + 1:04d}"   # (eleven characters, as a video's id)
                        standin.videos.append({"id": upload["video"], "body": upload["body"], "bytes": len(upload["data"]),
                                               "sha256": hashlib.sha256(bytes(upload["data"])).hexdigest()})
                if what == "gone":
                    with standin.lock:
                        standin.uploads.pop(found.group(1), None)
                return self.cut() if what in ("lost", "gone") else self.state(upload)

            def state(self, upload: dict) -> None:
                if upload["video"]:
                    return self.answer(200, {"id": upload["video"], **upload["body"]})
                self.answer(308, None, {"Range": f"bytes=0-{len(upload['data']) - 1}"} if upload["data"] else {})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def forget(self) -> None:
        """Every upload begun so far is unknown from now on (404), as one YouTube no longer keeps; the videos made
        stay."""
        with self.lock:
            self.uploads.clear()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def youtube(self):
        """The Google library's own YouTube client, with no sign-in, speaking to this stand-in and to nothing else:
        a request for any other address is refused before it is sent."""
        import httplib2
        from googleapiclient.discovery import build
        only = self.url

        class OnlyTheStandIn(httplib2.Http):
            def request(self, uri, *args, **kwargs):
                if not str(uri).startswith(only):
                    raise AssertionError(f"A test's upload asked for {uri}, which is not the stand-in at {only}")
                return super().request(uri, *args, **kwargs)

        http = OnlyTheStandIn(timeout=10)
        http.redirect_codes = set(http.redirect_codes) - {308}   # (as the library's own build_http: 308 is "go on", no redirect)
        service = build("youtube", "v3", http=http, static_discovery=True, client_options={"api_endpoint": only})
        service._rootDesc["rootUrl"] = only   # (an upload's address is made from this one: plain HTTP, on this computer)
        return service
