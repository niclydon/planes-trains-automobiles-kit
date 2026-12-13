"""main.py - the ESP32 LED matrix surface module for Overhead.

MicroPython firmware for an ESP32 driving a 32x24 monochrome
LED matrix (32 dots wide, 24 tall). It consumes the kit's
text-lines contract: the display player renders the ambient
surface as short text lines (nearest aircraft, then next
departures), and this module pages and scrolls those lines
across the dot field in the shared 3x5 font (font3x5.py).

Lines arrive two ways:
  * POST /lines to the device's HTTP server, plain text body,
    one line per row group (push_lines.py on the kit machine
    does this whenever the player's lines file changes), or
  * the device polls LINES_URL every POLL_S seconds, if set.

The last-mile panel driver is the one part that depends on
your wiring. `show(buf)` below receives a frame as a list of
24 integers, one per row, bit 31 = the leftmost dot, and must
put it on your panel. The shipped implementation prints the
frame to the serial console as text (the bench driver); the
README describes the two common wirings (a MAX7219-style
chain and a direct shift-register chain) and what to replace.

Config: edit the block below. Credentials live only in this
file on the device, never in the kit's config.
"""
import socket
import time

try:
    import network
except ImportError:  # CPython, for bench tests off hardware
    network = None

from font3x5 import FONT

# ---- config -------------------------------------------------
WIFI_SSID = "your-ssid"
WIFI_PASSWORD = "your-password"
HTTP_PORT = 80
LINES_URL = None          # e.g. "http://kitchen-pc:8090/led-matrix.txt"
POLL_S = 30
PAGE_S = 4                # seconds per page of lines
SCROLL_MS = 120           # marquee step interval
# -------------------------------------------------------------

COLS, ROWS = 32, 24
CHAR_W, LINE_H = 4, 6
LINES_PER_PAGE = ROWS // LINE_H   # 4


def connect_wifi():
    if network is None:
        return None
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if not wlan.isconnected():
        wlan.connect(WIFI_SSID, WIFI_PASSWORD)
        for _ in range(60):
            if wlan.isconnected():
                break
            time.sleep(0.5)
    return wlan


def render_line(rows_bits, line, y0, xoff):
    """Draw one line of text into the row-bit frame at y0,
    shifted left by xoff dots (the marquee position)."""
    for ci, ch in enumerate(str(line).upper()):
        glyph = FONT.get(ch, FONT["?"])
        gx = ci * CHAR_W - xoff
        if gx < -2 or gx >= COLS:
            continue
        for ry in range(5):
            bits = glyph[ry]
            for rx in range(3):
                if bits & (1 << (2 - rx)):
                    x = gx + rx
                    if 0 <= x < COLS and y0 + ry < ROWS:
                        rows_bits[y0 + ry] |= (1 << (COLS - 1 - x))


def render_page(lines, page, scroll_x):
    rows_bits = [0] * ROWS
    chunk = lines[page * LINES_PER_PAGE:(page + 1) * LINES_PER_PAGE]
    for li, line in enumerate(chunk):
        render_line(rows_bits, line, li * LINE_H, scroll_x)
    return rows_bits


def show(rows_bits):
    """BENCH DRIVER: print the frame to serial as text.

    Replace this with your panel driver: shift the 24 row
    values out in whatever order your wiring expects, latch,
    and repeat at whatever refresh your panel needs (the
    render loop calls show() every SCROLL_MS at most, so a
    multiplexed panel should refresh inside show() or on a
    timer).
    """
    for v in rows_bits:
        print("".join("#" if v & (1 << (COLS - 1 - x)) else "."
                      for x in range(COLS)))


class LineStore:
    def __init__(self):
        self.lines = ["OVERHEAD", "WAITING", "FOR DATA"]
        self.updated = time.time()

    def set(self, text):
        new = [ln.strip() for ln in text.split("\n") if ln.strip()]
        if new:
            self.lines = new
            self.updated = time.time()


def serve(store):
    addr = socket.getaddrinfo("0.0.0.0", HTTP_PORT)[0][-1]
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(addr)
    srv.listen(2)
    srv.settimeout(0.2)
    return srv


def handle_client(cl, store):
    try:
        req = cl.recv(2048).decode()
        head, _, body = req.partition("\r\n\r\n")
        if head.startswith("POST /lines"):
            store.set(body)
            cl.send("HTTP/1.0 200 OK\r\n\r\nok")
        elif head.startswith("GET /status"):
            cl.send("HTTP/1.0 200 OK\r\nContent-Type: text/plain\r\n\r\n"
                    "lines: %d\nupdated: %d\n"
                    % (len(store.lines), store.updated))
        else:
            cl.send("HTTP/1.0 404 Not Found\r\n\r\n")
    except Exception:
        pass
    finally:
        cl.close()


def main():
    wlan = connect_wifi()
    if wlan is not None:
        print("ip:", wlan.ifconfig()[0])
    store = LineStore()
    srv = serve(store)
    page = 0
    page_started = time.time()
    scroll_x = 0
    last_scroll = time.ticks_ms() if hasattr(time, "ticks_ms") else 0
    while True:
        try:
            cl, _ = srv.accept()
            handle_client(cl, store)
            page = 0
            page_started = time.time()
            scroll_x = 0
        except OSError:
            pass
        now = time.time()
        if now - page_started > PAGE_S:
            pages = max(1, -(-len(store.lines) // LINES_PER_PAGE))
            page = (page + 1) % pages
            page_started = now
            scroll_x = 0
        chunk = store.lines[page * LINES_PER_PAGE:
                            (page + 1) * LINES_PER_PAGE]
        widest = max([len(str(ln)) for ln in chunk] or [0]) * CHAR_W - COLS
        if widest > 0:
            tick = time.ticks_ms() if hasattr(time, "ticks_ms") \
                else int(now * 1000)
            if tick - last_scroll >= SCROLL_MS:
                last_scroll = tick
                scroll_x = scroll_x + 1 if scroll_x <= widest + 8 else 0
        show(render_page(store.lines, page, scroll_x))
        time.sleep(0.05)


if __name__ == "__main__":
    main()
