#!/usr/bin/env python3
"""render_matrix_preview.py - draw what the LED matrix shows.

The led-matrix surface receives text lines (frames/led-matrix.txt,
written by the display player). Its driver scrolls or pages
those lines across a 32x24 field of blue dots in a 3x5 pixel
font. This script renders one instant of that field as a PNG,
so the example can show the surface without photographing
hardware. Text is uppercased (the font has no lowercase) and
lines longer than the field are clipped at the right edge,
exactly as one instant of a scroll looks.

Usage: python3 render_matrix_preview.py [lines.txt] [out.png]
Defaults read and write inside this example's frames/ dir.
"""
import os
import sys

from PIL import Image, ImageDraw

# Classic 3x5 pixel font, rows top to bottom, '#' is a lit dot.
FONT = {
    "A": (".#.", "#.#", "###", "#.#", "#.#"),
    "B": ("##.", "#.#", "##.", "#.#", "##."),
    "C": (".##", "#..", "#..", "#..", ".##"),
    "D": ("##.", "#.#", "#.#", "#.#", "##."),
    "E": ("###", "#..", "##.", "#..", "###"),
    "F": ("###", "#..", "##.", "#..", "#.."),
    "G": (".##", "#..", "#.#", "#.#", ".##"),
    "H": ("#.#", "#.#", "###", "#.#", "#.#"),
    "I": ("###", ".#.", ".#.", ".#.", "###"),
    "J": ("..#", "..#", "..#", "#.#", ".#."),
    "K": ("#.#", "#.#", "##.", "#.#", "#.#"),
    "L": ("#..", "#..", "#..", "#..", "###"),
    "M": ("#.#", "###", "###", "#.#", "#.#"),
    "N": ("#.#", "###", "###", "###", "#.#"),
    "O": (".#.", "#.#", "#.#", "#.#", ".#."),
    "P": ("##.", "#.#", "##.", "#..", "#.."),
    "Q": (".#.", "#.#", "#.#", "##.", ".##"),
    "R": ("##.", "#.#", "##.", "#.#", "#.#"),
    "S": (".##", "#..", ".#.", "..#", "##."),
    "T": ("###", ".#.", ".#.", ".#.", ".#."),
    "U": ("#.#", "#.#", "#.#", "#.#", "###"),
    "V": ("#.#", "#.#", "#.#", "#.#", ".#."),
    "W": ("#.#", "#.#", "###", "###", "#.#"),
    "X": ("#.#", "#.#", ".#.", "#.#", "#.#"),
    "Y": ("#.#", "#.#", ".#.", ".#.", ".#."),
    "Z": ("###", "..#", ".#.", "#..", "###"),
    "0": ("###", "#.#", "#.#", "#.#", "###"),
    "1": (".#.", "##.", ".#.", ".#.", "###"),
    "2": ("##.", "..#", ".#.", "#..", "###"),
    "3": ("##.", "..#", ".#.", "..#", "##."),
    "4": ("#.#", "#.#", "###", "..#", "..#"),
    "5": ("###", "#..", "##.", "..#", "##."),
    "6": (".##", "#..", "##.", "#.#", ".#."),
    "7": ("###", "..#", ".#.", ".#.", ".#."),
    "8": (".#.", "#.#", ".#.", "#.#", ".#."),
    "9": (".#.", "#.#", ".##", "..#", "##."),
    " ": ("...", "...", "...", "...", "..."),
    ".": ("...", "...", "...", "...", ".#."),
    ",": ("...", "...", "...", ".#.", "#.."),
    ":": ("...", ".#.", "...", ".#.", "..."),
    "-": ("...", "...", "###", "...", "..."),
    "+": ("...", ".#.", "###", ".#.", "..."),
    "/": ("..#", "..#", ".#.", "#..", "#.."),
    "%": ("#.#", "..#", ".#.", "#..", "#.#"),
    "?": ("##.", "..#", ".#.", "...", ".#."),
}

COLS, ROWS = 32, 24          # the panel's dot field
CHAR_W, CHAR_H, LINE_H = 4, 5, 6
SCALE = 14                   # PNG pixels per dot pitch
DOT_R = 5                    # lit dot radius in PNG pixels
BG = (4, 8, 24)
LIT = (64, 140, 255)
UNLIT = (14, 24, 52)


def draw_field(lines):
    img = Image.new("RGB", (COLS * SCALE, ROWS * SCALE), BG)
    d = ImageDraw.Draw(img)
    for gy in range(ROWS):
        for gx in range(COLS):
            cx, cy = gx * SCALE + SCALE // 2, gy * SCALE + SCALE // 2
            d.ellipse([cx - 2, cy - 2, cx + 2, cy + 2], fill=UNLIT)
    for li, line in enumerate(lines[: ROWS // LINE_H]):
        y0 = li * LINE_H
        for ci, ch in enumerate(str(line).upper()):
            glyph = FONT.get(ch, FONT["?"])
            x0 = ci * CHAR_W
            for ry, row in enumerate(glyph):
                for rx, px in enumerate(row):
                    if px != "#":
                        continue
                    gx, gy = x0 + rx, y0 + ry
                    if gx >= COLS or gy >= ROWS:
                        continue
                    cx, cy = gx * SCALE + SCALE // 2, gy * SCALE + SCALE // 2
                    d.ellipse([cx - DOT_R, cy - DOT_R,
                               cx + DOT_R, cy + DOT_R], fill=LIT)
    return img


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    src = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        here, "frames", "led-matrix.txt")
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(
        here, "frames", "led-matrix.png")
    with open(src) as f:
        lines = [ln.rstrip("\n") for ln in f if ln.strip()]
    img = draw_field(lines)
    img.save(out)
    print("saved %s (%dx%d) from %d line(s)"
          % (out, img.width, img.height, len(lines)))


if __name__ == "__main__":
    main()
