#!/usr/bin/env python3
"""show.py - the show-request pattern: "put the trains on the map".

A show request is a small JSON file, data/show_request.json:

    {"surface": "main-panel", "view": "rail", "expires": 1734000000}

Anything can write one: this CLI, a voice assistant, a phone
shortcut, a button on the wall. The player polls for it and,
while it is unexpired, shows the requested view on the named
surface ("all" means every surface the view makes sense on).
When it expires the player falls back to its normal arbitration
and the file is removed, so a stale request can never wedge a
display on the wrong view. Requests are deliberately not a
queue and carry no priority: the newest write wins, expiry is
the only lifecycle.
"""
import argparse
import json
import os
import sys
import time

# Make `python3 -m display.show` work from a bare checkout as well
# as with src/ on PYTHONPATH.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

VIEWS = ("sky", "rail", "board")
SHOW_FILE = "show_request.json"


def _path(data_dir):
    return os.path.join(data_dir, SHOW_FILE)


def write_show_request(data_dir, surface="all", view="sky", seconds=120):
    """Write a show request expiring `seconds` from now.

    Returns the request dict that was written.
    """
    if view not in VIEWS:
        raise ValueError("view must be one of %s, got %r"
                         % (", ".join(VIEWS), view))
    req = {"surface": surface, "view": view,
           "expires": time.time() + float(seconds)}
    os.makedirs(data_dir, exist_ok=True)
    tmp = _path(data_dir) + ".tmp"
    with open(tmp, "w") as f:
        json.dump(req, f)
    os.replace(tmp, _path(data_dir))
    return req


def read_show_request(data_dir, now=None):
    """Return the active show request dict, or None.

    None means: no file, a malformed file, or an expired request.
    Expired files are removed as a side effect so the data dir
    does not accumulate dead requests.
    """
    if now is None:
        now = time.time()
    path = _path(data_dir)
    try:
        with open(path) as f:
            req = json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return None
    if not isinstance(req, dict):
        return None
    if req.get("view") not in VIEWS or "surface" not in req:
        return None
    try:
        expires = float(req["expires"])
    except (KeyError, TypeError, ValueError):
        return None
    if expires <= now:
        try:
            os.remove(path)
        except OSError:
            pass
        return None
    return req


def _data_dir_for_config(cfg, cfg_path):
    data_dir = (cfg.get("paths") or {}).get("data_dir", "data")
    if os.path.isabs(data_dir):
        return data_dir
    return os.path.join(os.path.dirname(os.path.abspath(cfg_path)),
                        data_dir)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Ask the Overhead player to show a view.")
    ap.add_argument("--config", required=True,
                    help="path to config.yaml")
    ap.add_argument("--surface", default="all",
                    help="surface name, or 'all' (default)")
    ap.add_argument("--view", default="sky", choices=VIEWS,
                    help="which view to show (default: sky)")
    ap.add_argument("--seconds", type=int, default=120,
                    help="how long the request stays active "
                         "(default: 120)")
    args = ap.parse_args(argv)

    from common.config import load_config
    cfg = load_config(args.config)
    data_dir = _data_dir_for_config(cfg, args.config)
    req = write_show_request(data_dir, surface=args.surface,
                             view=args.view, seconds=args.seconds)
    print("show %s on %s for %ds (expires %.0f)"
          % (req["view"], req["surface"], args.seconds, req["expires"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
