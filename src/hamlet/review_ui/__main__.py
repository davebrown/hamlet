import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import secrets
from urllib.parse import parse_qs, urlsplit

from .app import Conflict, ReviewApp


STATIC = Path(__file__).with_name("static")


def create_server(app, port=8765):
    token = secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def log_message(self, *args):
            pass

        def reply(self, status, content, mime="application/json"):
            if mime == "application/json":
                content = json.dumps(content, ensure_ascii=True).encode()
            elif isinstance(content, str):
                content = content.encode()
            self.send_response(status)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            styles = "'self' 'unsafe-inline'" if mime == "image/svg+xml" else "'self'"
            self.send_header("Content-Security-Policy",
                             f"default-src 'none'; script-src 'self'; style-src {styles}; "
                             "connect-src 'self'; img-src 'self' data:; base-uri 'none'; "
                             "frame-ancestors 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(content)

        def allowed(self, api=False):
            origin = f"http://127.0.0.1:{self.server.server_port}"
            if (self.headers.get("Host") != origin.removeprefix("http://")
                    or self.headers.get("Origin") not in (None, origin)
                    or self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none")):
                self.reply(403, {"error": "Only same-origin loopback requests are accepted."})
                return False
            supplied = self.headers.get("X-Hamlet-Token", "")
            if api and not secrets.compare_digest(supplied, token):
                self.reply(403, {"error": "Refresh the page to renew the local session."})
                return False
            return True

        @staticmethod
        def item_arguments(data):
            queue_id = data.get("queue_id")
            position = data.get("position")
            if (not isinstance(queue_id, str) or len(queue_id) != 64
                    or type(position) is not int or position < 0):
                raise ValueError("Invalid review item")
            return queue_id, position

        def do_GET(self):
            try:
                path = urlsplit(self.path)
                if not self.allowed(api=path.path.startswith("/api/")):
                    return
                assets = {"/": ("index.html", "text/html"),
                          "/app.js": ("app.js", "text/javascript"),
                          "/style.css": ("style.css", "text/css"),
                          "/pipeline.svg": ("audit-pipeline.svg", "image/svg+xml")}
                if path.path in assets:
                    filename, mime = assets[path.path]
                    content = (STATIC / filename).read_text()
                    if filename == "index.html":
                        content = content.replace("__SESSION_TOKEN__", token)
                    self.reply(200, content, mime)
                elif path.path == "/api/state":
                    queue_id = parse_qs(path.query).get("queue_id", [None])[0]
                    self.reply(200, app.state(queue_id))
                elif path.path == "/api/body":
                    query = parse_qs(path.query)
                    data = {"queue_id": query.get("queue_id", [""])[0],
                            "position": int(query.get("position", ["-1"])[0])}
                    self.reply(200, app.body(*self.item_arguments(data)))
                else:
                    self.reply(404, {"error": "Not found."})
            except (ValueError, KeyError, TypeError):
                self.reply(400, {"error": "Invalid request or unavailable review item."})
            except Exception:
                self.reply(500, {"error": "Unable to load private review data."})

        def do_POST(self):
            try:
                if not self.allowed(api=True):
                    return
                if self.headers.get("Content-Type") != "application/json":
                    self.reply(415, {"error": "JSON requests are required."})
                    return
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 8192:
                    self.reply(413, {"error": "Invalid request size."})
                    return
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise ValueError("Invalid request")
                notice = ""
                if self.path == "/api/decision":
                    queue_id, position = self.item_arguments(data)
                    app.decide(queue_id, position, data.get("label"), data.get("note", ""),
                               expected_review_id=data.get("expected_review_id"),
                               marketing_context=data.get("marketing_context"))
                elif self.path == "/api/review-unsure":
                    queue_id = app.review_unsure(data.get("queue_id"))
                elif self.path == "/api/find-similar":
                    queue_id, notice = app.find_similar(data.get("queue_id"))
                elif self.path == "/api/undo":
                    queue_id, review_id = data.get("queue_id"), data.get("review_id")
                    if not isinstance(queue_id, str) or type(review_id) is not int:
                        raise ValueError("Invalid undo request")
                    app.undo(queue_id, review_id)
                else:
                    self.reply(404, {"error": "Not found."})
                    return
                self.reply(200, {**app.state(queue_id), "notice": notice})
            except Conflict:
                self.reply(409, {"error": "Review changed in another tab. Refresh before continuing."})
            except (ValueError, KeyError, TypeError):
                self.reply(400, {"error": "Invalid review request."})
            except Exception:
                self.reply(500, {"error": "Review was not confirmed. Refresh before trying again."})

    return HTTPServer(("127.0.0.1", port), Handler)


def main(argv=None):
    os.umask(0o077)
    parser = argparse.ArgumentParser(description="Private, local human-label review workbench.")
    parser.add_argument("--data-root", type=Path,
                        default=Path(os.environ.get("HAMLET_DATA_ROOT", "~/hamlet-data")).expanduser())
    parser.add_argument("--benchmark", type=Path,
                        help="Existing private benchmark; defaults to the completed hosted benchmark")
    parser.add_argument("--account", help="Required only when the corpus has multiple accounts")
    parser.add_argument("--random-limit", type=int, default=1000)
    parser.add_argument("--seed", default="audit-pilot-1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    try:
        app = ReviewApp(args.data_root)
        app.prepare(args.benchmark, account=args.account, limit=args.random_limit, seed=args.seed)
        server = create_server(app, args.port)
    except Exception as error:
        print(f"Review UI could not start ({type(error).__name__}). Check corpus, manifest and port.",
              flush=True)
        return 1
    print(f"Review UI ready: http://127.0.0.1:{server.server_port}", flush=True)
    print("Local only. Decisions are saved in the private corpus. No mail or model APIs are called.",
          flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
