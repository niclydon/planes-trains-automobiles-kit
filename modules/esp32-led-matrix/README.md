# Module: esp32-led-matrix (ESP32 + 32x24 LED matrix)

The receiver half of an ambient text surface. The kit's
player reduces the sky and the departures to short text lines
(the `led-matrix` profile in `examples/surfaces/`); this
MicroPython firmware pages and scrolls those lines across a
32x24 single-colour dot field in a 3x5 pixel font. The matrix
never sees an image, and the kit never knows the panel exists
beyond a text file and an HTTP POST.

## Hardware

- Any ESP32 board running MicroPython 1.20 or later.
- A 32 wide x 24 tall monochrome LED matrix, or four 8x8
  modules arranged 4 across x 3 down, or any panel you can
  write a `show()` for.
- 3.3 V logic; power the panel separately if its current draw
  is more than the board's regulator likes (most are).

## The one part that is yours: `show(buf)`

Panel wiring is the thing no kit can know. `main.py` renders
each frame as a list of 24 integers (one per row, bit 31 =
leftmost dot) and calls `show(rows_bits)`. The shipped `show`
prints the frame to the serial console as text, which is
genuinely useful on the bench: you can watch the pages turn
before any panel is wired.

To drive real hardware, replace `show` with your panel's
driver:

- **MAX7219 chains** (common for 8x8 modules): use the
  MicroPython `max7219` driver shape: build the 32x24 frame in
  a `framebuf` in the module, blit each 8x8 block, and call
  `display.show()`. The frame format here converts directly:
  bit set = dot on.
- **Direct shift-register chains** (74HC595-style, the usual
  DIY large-panel wiring): shift each row's 32 bits out in
  your chain's order, latch, and scan rows inside `show` or on
  a timer interrupt. Keep the scan fast enough to avoid
  flicker (200 Hz per row is comfortable).

Everything above `show` (WiFi, HTTP, paging, scrolling, the
font) is wiring-independent and does not change.

## Install

1. Flash MicroPython to the ESP32 (esptool + the official
   firmware image).
2. Edit the config block at the top of `main.py`: WiFi
   credentials, and optionally `LINES_URL` if the device
   should poll instead of receiving pushes.
3. Copy `main.py` and `font3x5.py` to the board (Thonny,
   mpremote, or ampy). The board runs `main.py` on boot.
4. On the kit machine, run the bridge next to the player:

   ```sh
   python3 push_lines.py --file frames/led-matrix.txt \
       --url http://<device-ip>/lines
   ```

   Or serve the lines file over HTTP and set `LINES_URL` on
   the device.

## Behaviour

- Pages of 4 lines, `PAGE_S` seconds each; a line wider than
  the field scrolls as a marquee, then the page turns.
- Before the first push the panel says OVERHEAD / WAITING /
  FOR DATA. It never invents content to fill dots: an empty
  sky arrives from the kit as "NO FLIGHTS / SKY CLEAR" lines,
  and a down feed as "FEED DOWN".
- `GET /status` on the device reports the line count and the
  last update time.
- The font is shared with the kit: `font3x5.py` is generated
  from the same table as `examples/surfaces/
  render_matrix_preview.py`, so the preview PNG in that
  example is exactly what this firmware draws.
