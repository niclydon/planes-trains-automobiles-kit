#!/usr/bin/env python3
"""sinks.py - where a rendered frame goes for one surface.

A sink is the delivery end of a surface profile: the player
renders a PNG (or, for text surfaces, a list of text lines) and
hands it to the surface's sink without knowing what is on the
other end. Three sink types cover the setups in the guide:

  file      write the PNG to a path, atomically. Another program
            (a kiosk browser, a photo frame app, a sync folder)
            picks the file up. Also the zero-hardware way to try
            the kit: open the PNG.
  http      POST the PNG to a small display device on the local
            network that serves /image, /alert, /alert/clear and
            /status (the player contract in docs/display-targets).
  textfile  write text lines, atomically, for matrix or LED style
            surfaces whose own player consumes lines, not images.

Every sink implements push_image(png_bytes) and push_text(lines);
the ones that cannot do something treat it as a no-op, and the
alert channel (post_alert / clear_alert) is a no-op everywhere
except the HTTP sink. Network failures are logged to stderr and
reported by return value, never raised: one dead display must
not take the player loop down with it.
"""
import json
import os
import sys
import urllib.request


def _log(msg):
    sys.stderr.write("sinks: %s\n" % msg)
    sys.stderr.flush()


def _atomic_write(path, data):
    """Write bytes to path atomically (tmp file + os.replace).

    The tmp file lives in the same directory so the replace is a
    rename within one filesystem, and a reader never sees a
    half-written frame.
    """
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


class Sink:
    """Base sink: everything is a safe no-op.

    Concrete sinks override what they can actually do. The player
    can therefore call any method on any sink without checking
    the type first.
    """

    def __init__(self, surface_name):
        self.surface_name = surface_name

    def push_image(self, png_bytes):
        """Deliver one rendered frame. Returns True on success."""
        return False

    def push_text(self, lines):
        """Deliver text lines for a text surface. Returns True."""
        return False

    def post_alert(self, png_bytes):
        """Show an alert frame on the sink's alert channel."""
        return False

    def clear_alert(self):
        """Clear a previously posted alert."""
        return False

    def device_status(self):
        """Device-reported status dict, or None when unknown."""
        return None


class FileSink(Sink):
    """Writes each frame to a file path, atomically."""

    def __init__(self, surface_name, path):
        super().__init__(surface_name)
        self.path = path

    def push_image(self, png_bytes):
        try:
            _atomic_write(self.path, png_bytes)
            return True
        except OSError as e:
            _log("%s: file sink write to %s failed: %s"
                 % (self.surface_name, self.path, e))
            return False


class TextSink(Sink):
    """Writes text lines to a file path, atomically.

    Used by ambient surfaces (a dot-matrix panel, an LED ticker)
    whose own player reads lines and scrolls or pages them.
    Images cannot be delivered here; push_image is a no-op.
    """

    def __init__(self, surface_name, path):
        super().__init__(surface_name)
        self.path = path

    def push_text(self, lines):
        try:
            text = "\n".join(lines)
            if text:
                text += "\n"
            _atomic_write(self.path, text.encode("utf-8"))
            return True
        except OSError as e:
            _log("%s: text sink write to %s failed: %s"
                 % (self.surface_name, self.path, e))
            return False

    def push_image(self, png_bytes):
        _log("%s: text sink cannot show images; frame dropped"
             % self.surface_name)
        return False


class HttpSink(Sink):
    """POSTs frames to a display device over HTTP.

    Device contract (docs/display-targets.md):
      POST {url}/image         PNG body, replaces the frame
      POST {url}/alert         PNG body, shows an alert frame
      POST {url}/alert/clear   dismisses the alert frame
      GET  {url}/status        {"width": px, "height": px, ...}
    """

    def __init__(self, surface_name, url, timeout_s=10):
        super().__init__(surface_name)
        self.url = url.rstrip("/")
        self.timeout_s = timeout_s

    def _post(self, path, data, content_type):
        req = urllib.request.Request(
            self.url + path, data=data, method="POST",
            headers={"Content-Type": content_type})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                resp.read()
            return True
        except Exception as e:
            _log("%s: POST %s%s failed: %s"
                 % (self.surface_name, self.url, path, e))
            return False

    def push_image(self, png_bytes):
        return self._post("/image", png_bytes, "image/png")

    def post_alert(self, png_bytes):
        return self._post("/alert", png_bytes, "image/png")

    def clear_alert(self):
        return self._post("/alert/clear", b"", "text/plain")

    def device_status(self):
        try:
            with urllib.request.urlopen(self.url + "/status",
                                        timeout=self.timeout_s) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception:
            return None


def _resolve_path(cfg, path):
    """Resolve a sink path relative to the config file's folder."""
    if os.path.isabs(path):
        return path
    cfg_path = cfg.get("_path") if isinstance(cfg, dict) else None
    base = os.path.dirname(os.path.abspath(cfg_path)) if cfg_path else os.getcwd()
    return os.path.join(base, path)


def make_sink(surface, cfg):
    """Build the sink for one surface from its profile's sink dict.

    Raises ValueError on an unknown type or a missing URL: a
    misconfigured surface should fail loudly at startup (the
    player catches it per surface) rather than silently show
    nothing forever.
    """
    spec = surface.sink or {}
    kind = spec.get("type", "file")
    if kind == "file":
        path = spec.get("path") or ("frames/%s.png" % surface.name)
        return FileSink(surface.name, _resolve_path(cfg, path))
    if kind == "textfile":
        path = spec.get("path") or ("frames/%s.txt" % surface.name)
        return TextSink(surface.name, _resolve_path(cfg, path))
    if kind == "http":
        url = spec.get("url")
        if not url:
            raise ValueError(
                "surface %r: http sink needs a url" % surface.name)
        return HttpSink(surface.name, url,
                        timeout_s=spec.get("timeout_s", 10))
    raise ValueError("surface %r: unknown sink type %r"
                     % (surface.name, kind))
