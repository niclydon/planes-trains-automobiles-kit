#!/usr/bin/env python3
"""board.py - the departure board for companion and shared glass.

A board is read at a glance, so it spends its pixels on times,
not decoration. Two honesty rules:

  - A scheduled-only time is marked with "~" and never styled
    like a live prediction. A rider who trusts a "~" time as
    realtime has been misled by the display, not by the agency.
  - On a shared-room surface the board drops the user's own stop
    labels: the room sees that trains are running, not where the
    household's stop is.
"""
import os
import sys

from PIL import Image, ImageDraw

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from render import fonts  # noqa: E402
from render.palette import palette  # noqa: E402


def _scale(surface):
    return min(surface.width, surface.height) / 600.0


def _time_text(dep):
    minutes = dep.get("minutes")
    if minutes is None:
        text = str(dep.get("time_text") or "--")
    elif minutes < 1:
        text = "due"
    else:
        text = "%d min" % int(round(minutes))
    if not dep.get("realtime", True):
        text = "~" + text
    return text


def render_board(board, cfg, surface):
    """One departure-board frame at exactly the surface's size.

    board: [{label, departures: [{route, headsign, minutes,
    status, realtime}]}]. Stops render in order, departures in
    order, until the frame is full; what does not fit is dropped,
    never shrunk below the surface's type floor.
    """
    pal = palette(surface)
    img = Image.new("RGB", surface.size, pal["bg"])
    draw = ImageDraw.Draw(img)
    scale = _scale(surface)
    w, h = surface.size
    shared = surface.shared_reduction()

    head_size = surface.font_floor(int(round(22 * scale)))
    head_font = fonts.get_font(head_size, bold=True)
    header = "LIVE DEPARTURES" if shared else "DEPARTURES"
    draw.text((14, 10), header, font=head_font, fill=pal["accent"])
    _, head_h = fonts.measure(header, head_size, bold=True)
    y = 10 + head_h + 12

    stop_size = surface.font_floor(int(round(15 * scale)))
    stop_font = fonts.get_font(stop_size, bold=True)
    row_size = surface.font_floor(int(round(17 * scale)))
    row_font = fonts.get_font(row_size)
    row_time_font = fonts.get_font(row_size, bold=True)
    _, row_h = fonts.measure("Ag", row_size)
    row_step = row_h + 8
    _, stop_h = fonts.measure("Ag", stop_size, bold=True)
    stop_step = stop_h + 6

    for stop in board or []:
        deps = list(stop.get("departures") or [])
        if y + stop_step > h - 6:
            break
        if not shared:
            label = str(stop.get("label") or "")
            if label:
                draw.text((14, y), label, font=stop_font,
                          fill=pal["text"])
                y += stop_step
        if not deps:
            if y + row_step > h - 6:
                break
            draw.text((22, y), "no departures scheduled",
                      font=row_font, fill=pal["dim"])
            y += row_step
            continue
        for dep in deps:
            if y + row_step > h - 6:
                break
            route = str(dep.get("route_label") or dep.get("route") or "")
            headsign = str(dep.get("headsign") or "")
            left = ("%s  %s" % (route, headsign)).strip()
            if shared and not left:
                left = route
            draw.text((22, y), left, font=row_font, fill=pal["text"])
            ttext = _time_text(dep)
            tw, _ = fonts.measure(ttext, row_size, bold=True)
            draw.text((w - 14 - tw, y), ttext, font=row_time_font,
                      fill=pal["accent"] if dep.get("realtime", True)
                      else pal["dim"])
            status = dep.get("status")
            if status:
                sw, _ = fonts.measure(str(status), row_size)
                draw.text((w - 28 - tw - sw, y), str(status),
                          font=row_font, fill=pal["dim"])
            y += row_step
    return img


def render_board_message(surface, text):
    """A generic full-frame message (for example FEED DOWN).

    Used when a board surface has nothing honest to list: the
    message is the content, set large and centred.
    """
    pal = palette(surface)
    img = Image.new("RGB", surface.size, pal["bg"])
    draw = ImageDraw.Draw(img)
    scale = _scale(surface)
    size = surface.font_floor(int(round(26 * scale)))
    font = fonts.get_font(size, bold=True)
    # Greedy word wrap against the frame width.
    words = str(text).split()
    lines = []
    current = ""
    for word in words:
        trial = (current + " " + word).strip()
        tw, _ = fonts.measure(trial, size, bold=True)
        if tw <= surface.width - 28 or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    _, line_h = fonts.measure("Ag", size, bold=True)
    total_h = line_h * len(lines)
    y = max(6, (surface.height - total_h) // 2)
    for line in lines:
        tw, _ = fonts.measure(line, size, bold=True)
        draw.text(((surface.width - tw) // 2, y), line, font=font,
                  fill=pal["alert_bg"] if "DOWN" in line.upper()
                  else pal["text"])
        y += line_h
    return img
