#!/usr/bin/env python3
"""basemap.py - build and load the cached map under everything.

The renderers draw on a still map, not on live tiles: at build
time (and only then) this module downloads OpenStreetMap tiles,
stitches them, rescales to the surface's exact effective zoom,
and caches a PNG plus a small JSON sidecar describing the
projection. Frames then render offline in milliseconds.

Framing comes from the surface profile:
  sky  - home sits at the profile's home_pixel, at the profile's
         metres_per_pixel (falling back to view.sky in config).
  rail - the corridor centre (profile frame.center, falling back
         to view.rail.center, then home) sits at the frame centre.

Tiles are fetched at the nearest integer zoom and resampled by
the fractional remainder, so the cached image is at the exact
effective zoom the Projector metadata claims.

Attribution is drawn onto the cached image itself: the credit
travels with the map wherever the frame is shown. Map data is
(c) OpenStreetMap contributors, available under the ODbL; tile
use follows the OSM tile usage policy, which is why tiles are
fetched once and cached rather than per frame.

CLI:
  python3 -m render.basemap --config config.yaml \
      [--surface NAME] [--kind sky|rail|both] [--force]
"""
import argparse
import io
import json
import math
import os
import sys
import urllib.request

from PIL import Image, ImageDraw

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from common import geo  # noqa: E402
from common.config import home_latlon, load_config  # noqa: E402
from common.surface import load_surfaces  # noqa: E402
from render import fonts  # noqa: E402
from render.palette import palette  # noqa: E402

TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
USER_AGENT = ("Overhead/0.1 (personal home display; "
              "tiles cached at build time)")
ATTRIBUTION = "© OpenStreetMap contributors"
MAX_TILE_ZOOM = 19


def data_dir(cfg):
    """The configured data directory, absolute.

    Relative paths resolve against the config file's directory
    when known, else the working directory.
    """
    d = (cfg.get("paths") or {}).get("data_dir") or "data"
    if os.path.isabs(d):
        return d
    base = os.path.dirname(cfg["_path"]) if cfg.get("_path") else os.getcwd()
    return os.path.join(base, d)


def basemap_paths(cfg, surface, kind):
    d = data_dir(cfg)
    stem = os.path.join(d, "basemap-%s-%s" % (surface.name, kind))
    return stem + ".png", stem + ".json"


def _frame_spec(cfg, surface, kind):
    """(anchor_lat, anchor_lon, anchor_pixel, metres_per_pixel)."""
    home = home_latlon(cfg)
    view = cfg.get("view") or {}
    frame = surface.frame or {}
    if kind == "sky":
        sub = view.get("sky") or {}
        mpp = (frame.get("metres_per_pixel")
               or sub.get("metres_per_pixel") or 50.0)
        hp = frame.get("home_pixel") or sub.get("home_pixel")
        anchor_px = (float(hp[0]), float(hp[1])) if hp else \
            (surface.width / 2.0, 72.0)
        return home[0], home[1], anchor_px, float(mpp)
    sub = view.get("rail") or {}
    # A surface's frame describes its SKY framing. The rail frame
    # comes from view.rail, unless the profile carries an explicit
    # frame.rail sub-frame of its own.
    rail_frame = frame.get("rail") or {}
    mpp = (rail_frame.get("metres_per_pixel")
           or sub.get("metres_per_pixel") or 24.0)
    center = rail_frame.get("center") or sub.get("center")
    if center:
        anchor = (float(center[0]), float(center[1]))
    else:
        anchor = home
    return anchor[0], anchor[1], \
        (surface.width / 2.0, surface.height / 2.0), float(mpp)


def _fetch_tile(z, x, y):
    """One tile image, or None when the tile does not exist.

    Tile x wraps around the antimeridian; y outside the world is
    a genuine absence and yields None (the stitch leaves paper).
    """
    n = 2 ** z
    if y < 0 or y >= n:
        return None
    url = TILE_URL.format(z=z, x=x % n, y=y)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = resp.read()
        return Image.open(io.BytesIO(data)).convert("RGB")
    except Exception:
        return None


def _draw_attribution(img, surface):
    """Burn the OSM credit into the bottom-right corner."""
    pal = palette(surface)
    draw = ImageDraw.Draw(img, "RGBA")
    size = surface.font_floor(10)
    font = fonts.get_font(size)
    tw, th = fonts.measure(ATTRIBUTION, size)
    pad = 4
    x1 = img.width - pad
    y1 = img.height - pad
    x0 = x1 - tw - 2 * pad
    y0 = y1 - th - pad
    bg = pal["bg"] + (190,) if len(pal["bg"]) == 3 else pal["bg"]
    draw.rectangle([x0, y0, x1, y1], fill=bg)
    draw.text((x0 + pad, y0 + pad // 2), ATTRIBUTION,
              font=font, fill=pal["text"])


def _cache_fresh(cfg, surface, kind, zoom):
    png_path, json_path = basemap_paths(cfg, surface, kind)
    if not (os.path.exists(png_path) and os.path.exists(json_path)):
        return None
    try:
        with open(json_path) as f:
            meta = json.load(f)
    except Exception:
        return None
    if int(meta.get("width", -1)) != surface.width:
        return None
    if int(meta.get("height", -1)) != surface.height:
        return None
    if abs(float(meta.get("zoom", -1)) - zoom) > 0.01:
        return None
    return meta


def build_basemap(cfg, surface, kind, force=False):
    """Build (or reuse) the cached basemap for one surface.

    Returns (png_path, meta). Downloads tiles only on a cache
    miss or when force is set.
    """
    if kind not in ("sky", "rail"):
        raise ValueError("kind must be 'sky' or 'rail'")
    lat, lon, anchor_px, mpp = _frame_spec(cfg, surface, kind)
    zoom = geo.zoom_for_mpp(lat, mpp)
    png_path, json_path = basemap_paths(cfg, surface, kind)
    if not force:
        meta = _cache_fresh(cfg, surface, kind, zoom)
        if meta is not None:
            return png_path, meta

    tile_zoom = max(0, min(MAX_TILE_ZOOM, int(round(zoom))))
    scale = 2.0 ** (zoom - tile_zoom)  # effective px per tile px

    # Origin: the frame's top-left corner in global pixels at the
    # effective zoom, derived from the anchor's known pixel.
    ax, ay = geo.global_px(lat, lon, zoom)
    origin_x = ax - anchor_px[0]
    origin_y = ay - anchor_px[1]

    # The same window in tile-zoom global pixels, for stitching.
    ox_t = origin_x / scale
    oy_t = origin_y / scale
    w_t = surface.width / scale
    h_t = surface.height / scale
    tx0 = int(math.floor(ox_t / 256.0))
    ty0 = int(math.floor(oy_t / 256.0))
    tx1 = int(math.floor((ox_t + w_t) / 256.0))
    ty1 = int(math.floor((oy_t + h_t) / 256.0))

    pal = palette(surface)
    stitch = Image.new("RGB", ((tx1 - tx0 + 1) * 256,
                               (ty1 - ty0 + 1) * 256), pal["water"])
    for tx in range(tx0, tx1 + 1):
        for ty in range(ty0, ty1 + 1):
            tile = _fetch_tile(tile_zoom, tx, ty)
            if tile is None:
                continue
            stitch.paste(tile, ((tx - tx0) * 256, (ty - ty0) * 256))

    # Crop the exact window out of the stitch, then resample by
    # the fractional factor to land on the surface's exact size.
    left = int(round(ox_t - tx0 * 256))
    top = int(round(oy_t - ty0 * 256))
    window = stitch.crop((left, top,
                          left + int(round(w_t)),
                          top + int(round(h_t))))
    img = window.resize((surface.width, surface.height),
                        Image.LANCZOS)
    _draw_attribution(img, surface)

    os.makedirs(os.path.dirname(png_path), exist_ok=True)
    meta = {"zoom": zoom, "origin_x": origin_x, "origin_y": origin_y,
            "width": surface.width, "height": surface.height}
    img.save(png_path)
    with open(json_path, "w") as f:
        json.dump(meta, f, indent=2)
    return png_path, meta


def load_basemap(cfg, surface, kind):
    """(image, Projector) for a previously built basemap.

    Raises FileNotFoundError with build instructions when the
    cache is absent: a renderer must never silently draw on
    nothing and call the result a map.
    """
    png_path, json_path = basemap_paths(cfg, surface, kind)
    if not (os.path.exists(png_path) and os.path.exists(json_path)):
        raise FileNotFoundError(
            "no cached basemap for surface %r (%s); build it first: "
            "python3 -m render.basemap --config <config> "
            "--surface %s --kind %s"
            % (surface.name, kind, surface.name, kind))
    with open(json_path) as f:
        meta = json.load(f)
    img = Image.open(png_path).convert("RGB")
    if img.size != (surface.width, surface.height):
        img = img.resize((surface.width, surface.height), Image.LANCZOS)
    return img, geo.Projector(meta)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Build cached basemaps for Overhead surfaces.")
    ap.add_argument("--config", required=True)
    ap.add_argument("--surface", default=None,
                    help="surface name; default: all surfaces")
    ap.add_argument("--kind", default="both",
                    choices=("sky", "rail", "both"))
    ap.add_argument("--force", action="store_true",
                    help="refetch tiles even when the cache is fresh")
    args = ap.parse_args(argv)
    cfg = load_config(args.config)
    kinds = ("sky", "rail") if args.kind == "both" else (args.kind,)
    for surface in load_surfaces(cfg):
        if args.surface and surface.name != args.surface:
            continue
        for kind in kinds:
            path, meta = build_basemap(cfg, surface, kind,
                                       force=args.force)
            print("%s %s: %s (zoom %.3f)"
                  % (surface.name, kind, path, meta["zoom"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
