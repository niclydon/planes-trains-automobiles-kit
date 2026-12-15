#!/usr/bin/env python3
"""smoke_test.py - a no-network acceptance dry run for a fresh
Overhead config.

Builds a temporary config from config.example.yaml, pointed at
a temporary directory, with the two surfaces from the fictional
worked example (a 1024x600 landscape panel and a 480x640
portrait panel). Writes a synthetic state.json and synthetic
cached basemaps (so nothing touches the network), runs the
display player once, and asserts that one frame per surface
came out at exactly the profile's pixel size and is a real
rendered image rather than a flat placeholder.

This proves the config loads, the surfaces validate, the state
shape is accepted, and the render and push path works end to
end. It proves nothing about live feeds; AGENT_GUIDE.md ch. 11
is the live acceptance checklist.

Usage:  python3 scripts/smoke_test.py
Exit:   0 when every check passes, 1 otherwise.
"""
import json
import os
import subprocess
import sys
import tempfile
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(REPO_ROOT, "src")
sys.path.insert(0, SRC)

FAILURES = []


def check(name, ok, detail=""):
    print("%s %s%s" % ("PASS" if ok else "FAIL", name,
                       (" - " + detail) if detail else ""))
    if not ok:
        FAILURES.append(name)


def build_config(tmp):
    import yaml
    with open(os.path.join(REPO_ROOT, "config.example.yaml")) as f:
        cfg = yaml.safe_load(f)
    # The fictional worked example's home: a rounded, fictional
    # neighbourhood centroid. Labelled fictional here as
    # everywhere it appears.
    cfg["home"] = {"lat": 47.579, "lon": -122.311, "label": "HOME",
                   "timezone": "America/Los_Angeles"}
    cfg["sector"] = {"bearing_deg": [130, 250],
                     "max_distance_km": 25,
                     "max_altitude_ft": 8000,
                     "fetch_radius_nm": 20,
                     "poll_interval_s": 30,
                     "fix_freshness_s": 90,
                     "dead_reckon_max_age_s": 120}
    cfg["alerts"] = {"widebody": True, "within_km": None,
                     "below_ft": 2500, "helicopters": True}
    cfg["airports"] = {"home_airport": "KSEA", "finals": []}
    cfg["paths"] = {"data_dir": os.path.join(tmp, "data")}
    cfg["surfaces"] = [
        {"name": "kitchen-panel", "width_px": 1024,
         "height_px": 600, "orientation": "landscape",
         "color": "full", "role": "primary-map",
         "viewing_distance_m": 2.0, "min_type_px": 11,
         "layers": ["aircraft", "rail", "finals", "rings"],
         "density": "full", "alerts": "map",
         "frame": {"home_pixel": [512, 72], "metres_per_pixel": 61},
         "sink": {"type": "file",
                  "path": "frames/kitchen-panel.png"}},
        {"name": "desk-panel", "width_px": 480, "height_px": 640,
         "orientation": "portrait", "color": "full",
         "role": "primary-map", "viewing_distance_m": 0.6,
         "min_type_px": 11, "layers": ["aircraft", "rail"],
         "density": "reduced", "alerts": "card",
         "frame": {"home_pixel": [240, 90], "metres_per_pixel": 95},
         "sink": {"type": "file", "path": "frames/desk-panel.png"}},
    ]
    # No transit design in the smoke config; the board is not
    # exercised here. Services stay at their loopback defaults
    # and are never contacted by a primary-map sky frame.
    cfg["transit"] = dict(cfg.get("transit") or {},
                          routes=[], stops=[])
    cfg["services"] = dict(cfg.get("services") or {},
                           layered={"host": "127.0.0.1",
                                    "port": 18099})
    path = os.path.join(tmp, "config.yaml")
    with open(path, "w") as f:
        yaml.safe_dump(cfg, f, sort_keys=False)
    return cfg, path


def write_basemap(cfg, surface_raw):
    """A synthetic cached basemap: a patterned image plus the
    projection sidecar load_basemap expects, computed from the
    surface's own framing so the Projector math is real."""
    from PIL import Image, ImageDraw
    from common.geo import global_px, zoom_for_mpp
    from common.surface import Surface
    surface = Surface(surface_raw)
    home = cfg["home"]
    mpp = float(surface.frame.get("metres_per_pixel") or 61)
    hp = surface.frame.get("home_pixel") or [surface.width / 2.0, 72]
    zoom = zoom_for_mpp(home["lat"], mpp)
    ax, ay = global_px(home["lat"], home["lon"], zoom)
    meta = {"zoom": zoom, "origin_x": ax - hp[0],
            "origin_y": ay - hp[1],
            "width": surface.width, "height": surface.height}
    img = Image.new("RGB", surface.size, (24, 30, 38))
    draw = ImageDraw.Draw(img)
    for x in range(0, surface.width, 64):
        draw.line([(x, 0), (x, surface.height)], fill=(44, 54, 66))
    for y in range(0, surface.height, 64):
        draw.line([(0, y), (surface.width, y)], fill=(44, 54, 66))
    draw.ellipse([hp[0] - 30, hp[1] - 30, hp[0] + 30, hp[1] + 30],
                 outline=(90, 110, 130))
    data_dir = cfg["paths"]["data_dir"]
    os.makedirs(data_dir, exist_ok=True)
    stem = os.path.join(data_dir, "basemap-%s-sky" % surface.name)
    img.save(stem + ".png")
    with open(stem + ".json", "w") as f:
        json.dump(meta, f)


def write_state(cfg):
    now = time.time()
    home = cfg["home"]
    ksea = {"icao": "KSEA", "iata": "SEA",
            "name": "Seattle-Tacoma Intl", "city": "Seattle"}
    kden = {"icao": "KDEN", "iata": "DEN",
            "name": "Denver Intl", "city": "Denver"}
    aircraft = [
        {"hex": "a00001", "callsign": "ASA100", "lat": 47.512,
         "lon": -122.298, "altitude_ft": 3500, "heading_deg": 350,
         "ground_speed_kt": 210, "registration": None,
         "type_code": "B739", "description": "Boeing 737-900",
         "category": None, "seen_s": 1.0, "dist_km": 7.5,
         "bearing_deg": 172, "fix_time": now, "is_widebody": False,
         "is_helicopter": False,
         "route": {"origin": kden, "dest": ksea}},
        {"hex": "a00002", "callsign": "DAL200", "lat": 47.498,
         "lon": -122.205, "altitude_ft": 6200, "heading_deg": 300,
         "ground_speed_kt": 260, "registration": None,
         "type_code": "A359", "description": "Airbus A350-900",
         "category": None, "seen_s": 2.0, "dist_km": 12.1,
         "bearing_deg": 137, "fix_time": now, "is_widebody": True,
         "is_helicopter": False,
         "route": {"origin": None, "dest": None}},
    ]
    state = {"generated_at": now,
             "home": {"lat": home["lat"], "lon": home["lon"]},
             "sector": cfg["sector"],
             "feed_status": {"provider": "smoke", "ok": True,
                             "error": None, "fetched_at": now},
             "stale": False, "aircraft": aircraft, "alerts": []}
    data_dir = cfg["paths"]["data_dir"]
    os.makedirs(data_dir, exist_ok=True)
    with open(os.path.join(data_dir, "state.json"), "w") as f:
        json.dump(state, f)


def main():
    tmp = tempfile.mkdtemp(prefix="overhead-smoke-")
    cfg, cfg_path = build_config(tmp)
    for raw in cfg["surfaces"]:
        write_basemap(cfg, raw)
    write_state(cfg)

    from common.config import load_config
    try:
        load_config(cfg_path)
        check("config loads and validates", True)
    except Exception as e:
        check("config loads and validates", False, str(e))
        return 1

    env = dict(os.environ)
    env["PYTHONPATH"] = SRC + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.run(
        [sys.executable, "-m", "display.player",
         "--config", cfg_path, "--once"],
        cwd=REPO_ROOT, env=env, capture_output=True, text=True,
        timeout=120)
    check("player --once exits 0", proc.returncode == 0,
          (proc.stderr or "").strip().splitlines()[-1]
          if proc.returncode else "")
    if proc.returncode != 0:
        print(proc.stdout)
        print(proc.stderr)
        return 1

    from PIL import Image
    for raw in cfg["surfaces"]:
        frame = os.path.join(tmp, "frames", raw["name"] + ".png")
        if not os.path.exists(frame):
            check("frame for %s exists" % raw["name"], False,
                  frame)
            continue
        img = Image.open(frame)
        want = (raw["width_px"], raw["height_px"])
        check("frame for %s is exactly %sx%s"
              % (raw["name"], want[0], want[1]),
              img.size == want, "got %s" % (img.size,))
        colors = img.convert("RGB").getcolors(1 << 22)
        check("frame for %s is a real render, not a flat frame"
              % raw["name"],
              colors is None or len(colors) > 8,
              "%s colours" % (len(colors) if colors else "many"))

    check_layered(cfg_path, env)

    print("SMOKE %s (%d failure(s), scratch dir %s)"
          % ("FAILED" if FAILURES else "PASSED",
             len(FAILURES), tmp))
    return 1 if FAILURES else 0


def check_layered(cfg_path, env):
    """The layered page's server (guide ch. 7): page, feed,
    geometry, graded basemap and glyph routes all answer, and
    the feed carries the smoke state's aircraft."""
    import urllib.request
    base = "http://127.0.0.1:18099"
    proc = subprocess.Popen(
        [sys.executable, "-m", "display.layered_server",
         "--config", cfg_path, "--surface", "kitchen-panel"],
        cwd=REPO_ROOT, env=env, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True)
    try:
        page = None
        for _ in range(60):
            try:
                with urllib.request.urlopen(base + "/",
                                            timeout=2) as r:
                    page = r.read().decode("utf-8", "replace")
                break
            except Exception:
                if proc.poll() is not None:
                    break
                import time as _t
                _t.sleep(0.5)
        check("layered server serves the page",
              page is not None and "layered" in page.lower()
              and "OVERHEAD" in page or (page is not None
              and "canvas" in page),
              "" if page else "no response")

        def get(path):
            with urllib.request.urlopen(base + path,
                                        timeout=5) as r:
                return r.status, r.read()

        try:
            status, body = get("/feed.json")
            feed = json.loads(body)
            check("layered feed answers with the smoke traffic",
                  status == 200
                  and feed["counts"]["aircraft"] >= 1
                  and feed["theme"]["name"] in ("day", "night"),
                  "counts=%s" % (feed.get("counts"),))
        except Exception as e:
            check("layered feed answers with the smoke traffic",
                  False, str(e))
        try:
            status, body = get("/geometry.json")
            geom = json.loads(body)
            check("layered geometry carries projection + snap",
                  status == 200 and "projection" in geom
                  and geom.get("snap_px", 0) > 0
                  and geom["width"] == 1024,
                  "")
        except Exception as e:
            check("layered geometry carries projection + snap",
                  False, str(e))
        try:
            status, body = get("/basemap-night.png")
            check("layered graded night basemap answers",
                  status == 200 and body[:8] == b"\x89PNG\r\n\x1a\n",
                  "")
        except Exception as e:
            check("layered graded night basemap answers", False,
                  str(e))
        try:
            status, body = get("/glyphs.json")
            man = json.loads(body)
            status2, body2 = get("/glyphs/train-red-day.png")
            check("layered glyph library answers",
                  status == 200 and "train-red" in man["glyphs"]
                  and status2 == 200
                  and body2[:8] == b"\x89PNG\r\n\x1a\n",
                  "")
        except Exception as e:
            check("layered glyph library answers", False, str(e))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()


if __name__ == "__main__":
    sys.exit(main())
