#!/usr/bin/env python3
"""map_server.py - serve ONLY the kiosk viewer page and the latest frame.

The display half of the kiosk-display module. The kit's player
renders frames for the kiosk surface to a file sink; this server
publishes that one file, read-only, over HTTP:

  /         the full-screen viewer page (black, the frame fills
            the viewport, crossfading to each new frame)
  /map.png  the latest frame the player wrote

Everything else is 404. No directory listing, no other files,
no POST handlers: the display can only ever show the map, and
this server can only ever serve it. Before the first frame
exists, /map.png answers 503, so a kiosk that boots faster than
the player shows a blank black page rather than a stale or
invented image.

The player writes the frame atomically (temp file plus
rename), so a read here always returns a complete frame, never
a half-written one.

Run it:

    python3 map_server.py --frame frames/big-screen.png

--host/--port choose where it binds (default 0.0.0.0:8097, so a
separate display machine on the same LAN can reach it; bind
127.0.0.1 instead when the kiosk browser runs on this same
machine). --title sets the viewer page's title. This is a home
LAN protocol between two of the builder's own machines; do not
expose it to the internet.
"""
import argparse
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HTML_TEMPLATE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>{title}</title>
<meta http-equiv="refresh" content="3600">
<style>
  html, body {{ margin:0; padding:0; background:#000; overflow:hidden; height:100%; }}
  img.frame {{ position:fixed; inset:0; width:100vw; height:100vh; object-fit:fill; opacity:0; transition:opacity .4s linear; }}
</style></head>
<body>
<img id="a" class="frame"><img id="b" class="frame">
<script>
  var cur = document.getElementById('a'), nxt = document.getElementById('b');
  cur.src = '/map.png?t=' + Date.now(); cur.style.opacity = 1;
  function tick() {{
    var t = new Image();
    t.onload = function() {{
      nxt.src = t.src; nxt.style.opacity = 1; cur.style.opacity = 0;
      var tmp = cur; cur = nxt; nxt = tmp;
    }};
    t.src = '/map.png?t=' + Date.now();
  }}
  setInterval(tick, 10000);
</script>
</body></html>
"""


def make_handler(frame_path, html):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/" or self.path.startswith("/?"):
                self._send(200, "text/html; charset=utf-8", html)
            elif self.path.startswith("/map.png"):
                try:
                    with open(frame_path, "rb") as f:
                        data = f.read()
                except OSError:
                    self._send(503, "text/plain",
                               b"frame not rendered yet\n")
                    return
                self._send(200, "image/png", data)
            else:
                self._send(404, "text/plain", b"not found\n")

        def _send(self, code, ctype, body):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store, must-revalidate")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            pass

    return Handler


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--host", default="0.0.0.0",
                    help="bind address (default 0.0.0.0; use 127.0.0.1 "
                         "when the kiosk browser is on this machine)")
    ap.add_argument("--port", type=int, default=8097)
    ap.add_argument("--frame", default="map.png",
                    help="the frame file the player writes "
                         "(the kiosk surface's file-sink path)")
    ap.add_argument("--title", default="Sky Map",
                    help="viewer page title")
    args = ap.parse_args()

    frame = os.path.abspath(args.frame)
    html = HTML_TEMPLATE.format(title=args.title).encode("utf-8")
    server = ThreadingHTTPServer((args.host, args.port),
                                 make_handler(frame, html))
    server.serve_forever()


if __name__ == "__main__":
    main()
