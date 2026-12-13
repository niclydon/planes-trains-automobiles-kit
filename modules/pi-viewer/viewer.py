#!/usr/bin/env python3
"""viewer.py - the Pi surface module for Overhead.

A tiny fullscreen image viewer for a Raspberry Pi class board
driving an HDMI panel. It implements the kit's HTTP display
contract (docs/display-targets.md):

    POST /image        PNG body: the new frame to show
    POST /alert        JSON {"title": ..., "lines": [...],
                       "hold_s": N}: show an alert card
    POST /alert/clear  back to the current frame
    GET  /status       JSON health: last frame time, alert state

The viewer computes nothing about aircraft or trains. The
kit's player renders frames sized for this panel and pushes
them here; this module's whole job is to put them on the
glass and keep them there.

Display backends, in order:
  1. pygame fullscreen (the normal case on a Pi with a
     desktop or a bare X/Wayland session)
  2. --no-display: frames are decoded and kept in memory only;
     /status still answers. For bench testing off hardware.

Usage:
    python3 viewer.py [--port 8080] [--width 1024] [--height 600]
                      [--no-display]

Point the matching surface's sink at it:
    sink: {type: http, url: "http://panel.local:8080"}
"""
import argparse
import io
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image


class ViewerState:
    def __init__(self, width, height):
        self.width = width
        self.height = height
        self.frame = None            # PIL Image, latest pushed frame
        self.frame_at = None         # time.time() of last frame
        self.alert = None            # dict(title, lines, until)
        self.frames_received = 0
        self.lock = threading.Lock()


class Display:
    """pygame fullscreen when available; headless otherwise."""

    def __init__(self, state, no_display):
        self.state = state
        self.pygame = None
        self.screen = None
        if no_display:
            return
        try:
            import pygame
            pygame.init()
            self.screen = pygame.display.set_mode(
                (state.width, state.height), pygame.FULLSCREEN)
            pygame.mouse.set_visible(False)
            self.pygame = pygame
        except Exception as exc:  # no display, no pygame: stay headless
            print("viewer: display unavailable (%s); headless" % exc,
                  file=sys.stderr)

    def draw(self):
        if self.screen is None:
            return
        st = self.state
        with st.lock:
            frame = st.frame
            alert = st.alert
        img = frame
        if alert and alert["until"] > time.time():
            img = self._alert_image(alert)
        elif alert:
            with st.lock:
                if st.alert is alert:
                    st.alert = None
        if img is None:
            return
        raw = img.convert("RGB").tobytes()
        surf = self.pygame.image.fromstring(
            raw, (img.width, img.height), "RGB")
        self.screen.blit(surf, (0, 0))
        self.pygame.display.flip()

    def _alert_image(self, alert):
        from PIL import ImageDraw
        st = self.state
        img = Image.new("RGB", (st.width, st.height), (10, 10, 16))
        d = ImageDraw.Draw(img)
        d.rectangle([0, 0, st.width - 1, st.height - 1],
                    outline=(240, 200, 60), width=6)
        y = st.height // 4
        d.text((40, y), str(alert.get("title") or "ALERT"),
               fill=(255, 220, 90))
        for line in alert.get("lines") or []:
            y += 28
            d.text((40, y), str(line), fill=(240, 240, 240))
        return img


def make_handler(state):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _json(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path != "/status":
                self._json(404, {"ok": False, "error": "not found"})
                return
            with state.lock:
                self._json(200, {
                    "ok": True, "module": "pi-viewer",
                    "size": [state.width, state.height],
                    "frames_received": state.frames_received,
                    "last_frame_at": state.frame_at,
                    "alert_active": bool(
                        state.alert
                        and state.alert["until"] > time.time()),
                })

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            if self.path == "/image":
                try:
                    img = Image.open(io.BytesIO(body))
                    img.load()
                except Exception as exc:
                    self._json(400, {"ok": False, "error": str(exc)})
                    return
                with state.lock:
                    state.frame = img.convert("RGB")
                    state.frame_at = time.time()
                    state.frames_received += 1
                self._json(200, {"ok": True,
                                 "size": [img.width, img.height]})
            elif self.path == "/alert":
                try:
                    payload = json.loads(body or b"{}")
                except Exception as exc:
                    self._json(400, {"ok": False, "error": str(exc)})
                    return
                hold = float(payload.get("hold_s") or 60)
                with state.lock:
                    state.alert = {
                        "title": payload.get("title"),
                        "lines": payload.get("lines") or [],
                        "until": time.time() + hold,
                    }
                self._json(200, {"ok": True, "hold_s": hold})
            elif self.path == "/alert/clear":
                with state.lock:
                    state.alert = None
                self._json(200, {"ok": True})
            else:
                self._json(404, {"ok": False, "error": "not found"})

    return Handler


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--width", type=int, default=1024)
    ap.add_argument("--height", type=int, default=600)
    ap.add_argument("--no-display", action="store_true")
    args = ap.parse_args()

    state = ViewerState(args.width, args.height)
    display = Display(state, args.no_display)
    server = ThreadingHTTPServer(("0.0.0.0", args.port),
                                 make_handler(state))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print("pi-viewer on :%d (%dx%d)%s"
          % (args.port, args.width, args.height,
             "" if display.screen else ", headless"))
    try:
        while True:
            display.draw()
            if display.pygame is not None:
                for event in display.pygame.event.get():
                    if event.type == display.pygame.QUIT:
                        return
            time.sleep(0.25)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
