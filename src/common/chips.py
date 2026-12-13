#!/usr/bin/env python3
"""chips.py - label ("chip") layout shared by the renderers.

A chip is a small rounded label box anchored near a plotted
object. Placement is collision-avoiding: candidate offsets are
tried in a fixed order and the first one that stays inside the
frame and does not overlap an already-placed chip wins; if none
fits, the chip is clamped inside the frame (the caller may also
choose to drop it when a surface's label budget is spent).

Font handling is deliberately duck-typed: callers pass a `measure`
function (text, size) -> (width_px, height_px) so this module has
no Pillow dependency and is unit-testable without fonts.
"""

# Candidate anchor offsets, tried in order, as functions of the
# chip size (w, h): prefer above-right, then below-right, then the
# mirrored left side, then centred vertically.
def _candidates(w, h):
    return [
        (14, -h - 8),
        (14, 10),
        (-w - 14, -h - 8),
        (-w - 14, 10),
        (14, -h // 2),
        (-w - 14, -h // 2),
    ]


class ChipPlacer:
    """Places chips on one frame, remembering what is placed."""

    def __init__(self, width, height, margin=4):
        self.width = width
        self.height = height
        self.margin = margin
        self.placed = []  # (x, y, w, h)

    def _free(self, x, y, w, h):
        for (px, py, pw, ph) in self.placed:
            if (x < px + pw + 2 and px < x + w + 2
                    and y < py + ph + 2 and py < y + h + 2):
                return False
        return True

    def _inside(self, x, y, w, h):
        m = self.margin
        return (m <= x and x + w <= self.width - m
                and m <= y and y + h <= self.height - m)

    def place(self, anchor_x, anchor_y, w, h):
        """Return (x, y) for a chip of size (w, h) near the anchor.

        Tries the candidate offsets; falls back to the clamped
        above-right position so the caller always gets a spot.
        The spot is recorded either way.
        """
        for ox, oy in _candidates(w, h):
            x, y = anchor_x + ox, anchor_y + oy
            if self._inside(x, y, w, h) and self._free(x, y, w, h):
                self.placed.append((x, y, w, h))
                return x, y
        x = min(max(self.margin, anchor_x + 14),
                max(self.margin, self.width - w - self.margin))
        y = min(max(self.margin, anchor_y - h - 8),
                max(self.margin, self.height - h - self.margin))
        self.placed.append((x, y, w, h))
        return x, y

    def reserve(self, x, y, w, h):
        """Mark a rect as occupied without placing a chip there
        (titles, legends, logos, the home marker)."""
        self.placed.append((x, y, w, h))

    def fits(self, w, h):
        """True if a chip this size could fit the frame at all."""
        return (w <= self.width - 2 * self.margin
                and h <= self.height - 2 * self.margin)


def chip_size(lines, measure, pad_x=14, pad_y=7, line_gap=3):
    """Pixel size of a chip holding `lines` = [(text, font_size)].

    `measure(text, size)` returns (width, height) for one line.
    """
    widths = []
    heights = []
    for text, size in lines:
        w, h = measure(text, size)
        widths.append(w)
        heights.append(h)
    w = int(max(widths)) + pad_x if widths else pad_x
    h = int(sum(heights) + line_gap * max(0, len(lines) - 1)) + pad_y
    return w, h
