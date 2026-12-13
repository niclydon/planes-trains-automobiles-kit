#!/usr/bin/env python3
"""push_lines.py - bridge the kit's lines file to the device.

The display player's textfile sink writes the ambient
surface's lines to a file on the kit machine. This bridge
watches that file and POSTs its contents to the ESP32 module
whenever it changes, so the panel stays current without the
device polling anything.

Usage:
    python3 push_lines.py --file frames/led-matrix.txt \
        --url http://led-matrix.local/lines [--interval 2]
"""
import argparse
import time
import urllib.request


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--file", required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--interval", type=float, default=2.0)
    args = ap.parse_args()

    last = None
    while True:
        try:
            with open(args.file, "rb") as f:
                data = f.read()
            if data != last:
                req = urllib.request.Request(
                    args.url, data=data,
                    headers={"Content-Type": "text/plain"},
                    method="POST")
                urllib.request.urlopen(req, timeout=5).read()
                last = data
                print("pushed %d byte(s)" % len(data))
        except Exception as exc:
            print("push failed: %s" % exc)
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
