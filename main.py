#!/usr/bin/env python3
"""One Image: The Fridge at 3 A.M. -- make.fun entry.

Pure-stdlib Python (no Pillow/numpy: the grader runs vanilla Python).
Draws one 1024x768 PNG of a fridge's secret 3 a.m. night life and writes
it to /output/entry.png (falls back to ./output/entry.png when /output
is not writable, e.g. local testing).

The joke, readable in two seconds at thumbnail size: THE GREAT EGG-SCAPE.
While the milk carton sleeps on guard duty, one egg has slipped out of
its carton and is rappelling down the shelf on a thread, bandana on,
while the other eggs watch from the carton and the carrots peek out of
the crisper drawer below. One frame, one story, told by the food.
"""

import math
import os
import struct
import sys
import zlib

W, H = 1024, 768
SS = 2  # supersampling factor: draw at 2048x1536, downsample for smooth edges
SW, SH = W * SS, H * SS


# --------------------------------------------------------------------------
# Tiny raster canvas (RGB bytearray, supersampled)
# --------------------------------------------------------------------------
class Canvas:
    def __init__(self, w, h):
        self.w = w
        self.h = h
        self.px = bytearray(w * h * 3)

    def set(self, x, y, rgb):
        if 0 <= x < self.w and 0 <= y < self.h:
            i = (y * self.w + x) * 3
            self.px[i] = rgb[0]
            self.px[i + 1] = rgb[1]
            self.px[i + 2] = rgb[2]

    def get(self, x, y):
        x = min(max(x, 0), self.w - 1)
        y = min(max(y, 0), self.h - 1)
        i = (y * self.w + x) * 3
        return (self.px[i], self.px[i + 1], self.px[i + 2])

    def blend(self, x, y, rgb, a):
        """Alpha-blend rgb over the pixel at (x, y); a in 0..1."""
        if a <= 0:
            return
        if a >= 1:
            self.set(x, y, rgb)
            return
        if 0 <= x < self.w and 0 <= y < self.h:
            i = (y * self.w + x) * 3
            self.px[i] = int(rgb[0] * a + self.px[i] * (1 - a))
            self.px[i + 1] = int(rgb[1] * a + self.px[i + 1] * (1 - a))
            self.px[i + 2] = int(rgb[2] * a + self.px[i + 2] * (1 - a))

    def fill_rect(self, x0, y0, x1, y1, rgb, a=1.0):
        x0, x1 = sorted((int(x0), int(x1)))
        y0, y1 = sorted((int(y0), int(y1)))
        x0 = max(x0, 0)
        y0 = max(y0, 0)
        x1 = min(x1, self.w)
        y1 = min(y1, self.h)
        for y in range(y0, y1):
            base = (y * self.w + x0) * 3
            if a >= 1:
                for x in range(x0, x1):
                    i = base + (x - x0) * 3
                    self.px[i] = rgb[0]
                    self.px[i + 1] = rgb[1]
                    self.px[i + 2] = rgb[2]
            else:
                for x in range(x0, x1):
                    self.blend(x, y, rgb, a)

    def vgrad_rect(self, x0, y0, x1, y1, top, bottom):
        """Vertical gradient rectangle."""
        x0, x1 = sorted((int(x0), int(x1)))
        y0, y1 = sorted((int(y0), int(y1)))
        if y1 <= y0:
            return
        for y in range(max(y0, 0), min(y1, self.h)):
            t = (y - y0) / (y1 - y0)
            rgb = tuple(int(top[c] + (bottom[c] - top[c]) * t) for c in range(3))
            self.fill_rect(x0, y, x1, y + 1, rgb)

    def ellipse(self, cx, cy, rx, ry, rgb, a=1.0):
        """Filled ellipse."""
        cx, cy, rx, ry = int(cx), int(cy), int(rx), int(ry)
        if rx <= 0 or ry <= 0:
            return
        for y in range(max(cy - ry, 0), min(cy + ry + 1, self.h)):
            dy = (y - cy) / ry
            dx = rx * math.sqrt(max(0.0, 1.0 - dy * dy))
            x0 = int(cx - dx)
            x1 = int(cx + dx) + 1
            self.fill_rect(x0, y, x1, y + 1, rgb, a)

    def circle(self, cx, cy, r, rgb, a=1.0):
        self.ellipse(cx, cy, r, r, rgb, a)

    def ring(self, cx, cy, r, width, rgb, a=1.0):
        for yy in range(int(cy - r - 1), int(cy + r + 2)):
            for xx in range(int(cx - r - 1), int(cx + r + 2)):
                d = math.hypot(xx - cx, yy - cy)
                if abs(d - r) <= width / 2.0:
                    self.blend(xx, yy, rgb, a)

    def line(self, x0, y0, x1, y1, rgb, width=1, a=1.0):
        """Thick anti-aliased-ish line (draws overlapping circles along it)."""
        x0, y0, x1, y1 = float(x0), float(y0), float(x1), float(y1)
        length = math.hypot(x1 - x0, y1 - y0)
        steps = max(1, int(length))
        r = width / 2.0
        for i in range(steps + 1):
            t = i / steps
            x = x0 + (x1 - x0) * t
            y = y0 + (y1 - y0) * t
            self.circle(int(round(x)), int(round(y)), max(1, int(round(r))), rgb, a)

    def poly(self, pts, rgb, a=1.0):
        """Filled polygon via scanline fill."""
        if len(pts) < 3:
            return
        ys = [p[1] for p in pts]
        y0, y1 = int(min(ys)), int(max(ys))
        n = len(pts)
        for y in range(max(y0, 0), min(y1 + 1, self.h)):
            xs = []
            for i in range(n):
                x0, ya = pts[i]
                x1, yb = pts[(i + 1) % n]
                if (ya <= y < yb) or (yb <= y < ya):
                    t = (y - ya) / (yb - ya)
                    xs.append(x0 + (x1 - x0) * t)
            xs.sort()
            for k in range(0, len(xs) - 1, 2):
                self.fill_rect(int(xs[k]), y, int(xs[k + 1]) + 1, y + 1, rgb, a)

    def arc(self, cx, cy, r, a0, a1, rgb, width=1, a=1.0):
        """Arc from angle a0 to a1 (radians, 0 = east, positive = clockwise/down)."""
        steps = max(8, int(abs(a1 - a0) * r))
        for i in range(steps + 1):
            t = a0 + (a1 - a0) * i / steps
            x = cx + r * math.cos(t)
            y = cy + r * math.sin(t)
            self.circle(int(round(x)), int(round(y)), max(1, width // 2), rgb, a)

    def rrect(self, x0, y0, x1, y1, rad, rgb, a=1.0):
        """Filled rounded rectangle."""
        rad = min(rad, (x1 - x0) // 2, (y1 - y0) // 2)
        self.fill_rect(x0 + rad, y0, x1 - rad, y1, rgb, a)
        self.fill_rect(x0, y0 + rad, x1, y1 - rad, rgb, a)
        for cx, cy in ((x0 + rad, y0 + rad), (x1 - rad, y0 + rad),
                       (x0 + rad, y1 - rad), (x1 - rad, y1 - rad)):
            self.ellipse(cx, cy, rad, rad, rgb, a)

    def radial_glow(self, cx, cy, r, rgb, peak_a, falloff=2.0):
        """Soft radial glow: alpha falls off with distance."""
        r = int(r)
        for y in range(max(cy - r, 0), min(cy + r + 1, self.h)):
            for x in range(max(cx - r, 0), min(cx + r + 1, self.w)):
                d = math.hypot(x - cx, y - cy) / r
                if d < 1:
                    a = peak_a * (1 - d) ** falloff
                    self.blend(x, y, rgb, a)


def lerp(c1, c2, t):
    return tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))


def shade(rgb, f):
    """Multiply colour by factor f (darken <1, brighten >1), clamped."""
    return tuple(min(255, max(0, int(c * f))) for c in rgb)


# --------------------------------------------------------------------------
# PNG encoder (stdlib only)
# --------------------------------------------------------------------------
def encode_png(rgb_bytes, w, h):
    def chunk(typ, data):
        c = struct.pack(">I", len(data)) + typ + data
        return c + struct.pack(">I", zlib.crc32(typ + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    raw = bytearray()
    stride = w * 3
    for y in range(h):
        raw.append(0)  # filter: none
        raw += rgb_bytes[y * stride:(y + 1) * stride]
    idat = zlib.compress(bytes(raw), 9)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", idat) + chunk(b"IEND", b""))


def downsample(cv):
    """Average each SSxSS block into the final W x H image."""
    out = bytearray(W * H * 3)
    n = SS * SS
    for y in range(H):
        for x in range(W):
            r = g = b = 0
            for dy in range(SS):
                base = ((y * SS + dy) * SW + x * SS) * 3
                for dx in range(SS):
                    i = base + dx * 3
                    r += cv.px[i]
                    g += cv.px[i + 1]
                    b += cv.px[i + 2]
            o = (y * W + x) * 3
            out[o] = r // n
            out[o + 1] = g // n
            out[o + 2] = b // n
    return bytes(out)


# --------------------------------------------------------------------------
# Scene: the great egg-scape (all coordinates in 1024x768 final space)
# --------------------------------------------------------------------------
S = SS
cv = None  # set in main()


def E(cx, cy, rx, ry, c, a=1.0):
    cv.ellipse(cx * S, cy * S, rx * S, ry * S, c, a)


def C(cx, cy, r, c, a=1.0):
    cv.circle(cx * S, cy * S, r * S, c, a)


def R(x0, y0, x1, y1, c, a=1.0):
    cv.fill_rect(x0 * S, y0 * S, x1 * S, y1 * S, c, a)


def RR(x0, y0, x1, y1, rad, c, a=1.0):
    cv.rrect(x0 * S, y0 * S, x1 * S, y1 * S, rad * S, c, a)


def L(x0, y0, x1, y1, c, w=1, a=1.0):
    cv.line(x0 * S, y0 * S, x1 * S, y1 * S, c, w * S, a)


def P(pts, c, a=1.0):
    cv.poly([(x * S, y * S) for x, y in pts], c, a)


def A(cx, cy, r, a0, a1, c, w=1, a=1.0):
    cv.arc(cx * S, cy * S, r * S, a0, a1, c, w * S, a)


def glow(cx, cy, r, c, peak, falloff=2.0):
    cv.radial_glow(cx * S, cy * S, r * S, c, peak, falloff)


def face(cx, cy, dx, look=(0, 0), size=1.0, happy=True, sleepy=False):
    """Two cartoon eyes + smile at (cx, cy). look = pupil offset direction."""
    ex, ey = 11 * size, 13 * size
    lx, ly = look
    if not sleepy:
        for sgn in (-1, 1):
            exx = cx + sgn * dx
            E(exx, cy, ex, ey, (255, 255, 255))
            C(exx + lx, cy + ly, 5.5 * size, (26, 26, 30))
            C(exx + lx - 1.5 * size, cy + ly - 1.5 * size, 1.8 * size,
              (255, 255, 255))
    if sleepy:
        # closed eyes: downward arcs instead of open eyes
        for sgn in (-1, 1):
            A(cx + sgn * dx, cy - 2, 10 * size, 0.15 * math.pi,
              0.85 * math.pi, (26, 26, 30), w=2.5 * size)
    elif happy:
        A(cx, cy + 16 * size, 12 * size, 0.15 * math.pi, 0.85 * math.pi,
          (26, 26, 30), w=2.5 * size)


def draw_z(x, y, size, c, a=0.85):
    """A little 'Z' drawn with three strokes."""
    L(x, y, x + size, y, c, 2.5, a)
    L(x + size, y, x, y + size, c, 2.5, a)
    L(x, y + size, x + size, y + size, c, 2.5, a)


def draw_scene():
    # ---- fridge interior: back wall, side walls, floor ----
    cv.vgrad_rect(0, 0, SW, SH, (31, 62, 72), (13, 30, 38))
    R(0, 0, 64, 768, (16, 36, 44))          # left wall
    R(960, 0, 1024, 768, (16, 36, 44))      # right wall
    R(0, 700, 1024, 768, (10, 22, 28))      # floor
    # wall panel seams + faint shelf shadows
    L(64, 0, 64, 700, (10, 24, 30), 3)
    L(960, 0, 960, 700, (10, 24, 30), 3)
    R(64, 226, 960, 236, (8, 20, 26), 0.55)   # shadow under top shelf
    R(64, 450, 960, 460, (8, 20, 26), 0.55)   # shadow under middle shelf

    # ---- warm bulb glow + light cone ----
    glow(512, 60, 420, (255, 205, 110), 0.5, 2.2)
    P([(468, 58), (556, 58), (740, 660), (284, 660)], (255, 210, 120), 0.10)
    P([(488, 58), (536, 58), (660, 640), (364, 640)], (255, 215, 130), 0.07)
    # bulb socket + bulb
    RR(492, 8, 532, 34, 6, (52, 58, 62))
    C(512, 52, 24, (255, 232, 160))
    C(512, 52, 15, (255, 244, 200))
    glow(512, 52, 90, (255, 220, 140), 0.65, 2.0)

    # ---- little wall clock: 3:00 ----
    C(905, 92, 36, (30, 44, 50))
    C(905, 92, 32, (232, 240, 236))
    C(905, 92, 3, (40, 44, 48))
    L(905, 92, 905, 66, (40, 44, 48), 3)      # minute hand: 12
    L(905, 92, 927, 92, (40, 44, 48), 3)      # hour hand: 3
    for ang in range(0, 360, 30):
        t = math.radians(ang)
        x0 = 905 + 27 * math.cos(t)
        y0 = 92 + 27 * math.sin(t)
        x1 = 905 + 30 * math.cos(t)
        y1 = 92 + 30 * math.sin(t)
        L(x0, y0, x1, y1, (90, 100, 104), 2)

    # ---- top shelf board ----
    RR(64, 212, 960, 228, 5, (58, 94, 106))
    R(64, 212, 960, 216, (86, 128, 140), 0.8)

    # ---- egg carton (open) on the top shelf ----
    # low back rim of the open carton
    RR(170, 158, 550, 176, 6, (150, 168, 162))
    # carton base
    RR(170, 172, 550, 212, 8, (185, 202, 196))
    R(170, 172, 550, 180, (205, 220, 214))
    # eggs in cups: positions 210, 280, 350, [420 EMPTY], 490
    egg_x = [210, 280, 350, 490]
    for ex in egg_x:
        E(ex, 152, 27, 36, (255, 248, 232))
        E(ex - 6, 142, 12, 16, (255, 255, 250), 0.7)
    # empty cup where the escapee sat
    E(420, 168, 24, 12, (110, 128, 122))
    E(420, 166, 20, 9, (70, 88, 82))
    # the watching eggs: left one looks right, right one looks down-right
    face(210, 148, 12, look=(2, 1), size=0.85)
    face(280, 148, 12, look=(2, 1), size=0.85)
    face(350, 148, 12, look=(3, 2), size=0.85)
    face(490, 148, 12, look=(3, 3), size=0.85)
    # one egg waving a tiny arm toward the escapee
    L(516, 168, 540, 150, (255, 248, 232), 5)
    C(540, 148, 5, (255, 248, 232))

    # ---- small jam jar, top shelf right ----
    RR(820, 168, 896, 212, 8, (146, 74, 62))
    RR(820, 168, 896, 182, 8, (120, 58, 48))
    RR(836, 150, 880, 170, 6, (90, 96, 100))
    E(858, 190, 14, 8, (120, 58, 48))

    # ---- the rope + the escaping egg (hero, centre, between the shelves) ----
    L(600, 228, 600, 296, (226, 210, 170), 4)
    C(600, 230, 5, (226, 210, 170))
    # soft warm halo so the hero pops out of the dark
    glow(600, 358, 170, (255, 205, 110), 0.20, 2.0)
    # hero egg body
    E(600, 358, 50, 62, (255, 246, 228))
    # shading crescent on the right
    E(624, 366, 28, 48, (238, 222, 196), 0.55)
    E(594, 342, 17, 22, (255, 255, 252), 0.8)
    # red bandana with knot + fluttering tails
    A(600, 358, 48, math.pi * 1.05, math.pi * 1.95, (214, 48, 49), w=18)
    P([(556, 316), (540, 292), (566, 298)], (214, 48, 49))
    P([(566, 298), (548, 278), (572, 286)], (178, 34, 36))
    C(556, 316, 7, (178, 34, 36))
    # arms gripping the rope above
    L(568, 366, 594, 306, (255, 246, 228), 7)
    L(632, 366, 606, 306, (255, 246, 228), 7)
    C(594, 304, 6, (255, 246, 228))
    C(606, 304, 6, (255, 246, 228))
    # dangling feet, just above the middle shelf
    L(584, 416, 580, 432, (255, 246, 228), 6)
    L(616, 416, 620, 432, (255, 246, 228), 6)
    # hero face: big eyes looking down, nervous-determined smile
    face(600, 358, 19, look=(1, 5), size=1.3)
    # blush
    E(574, 384, 8, 5, (240, 150, 130), 0.6)
    E(626, 384, 8, 5, (240, 150, 130), 0.6)

    # ---- middle shelf board ----
    RR(64, 436, 960, 452, 5, (58, 94, 106))
    R(64, 436, 960, 440, (86, 128, 140), 0.8)

    # ---- milk carton, asleep on guard duty (middle shelf, left) ----
    P([(112, 436), (118, 330), (206, 330), (212, 436)], (240, 244, 238))
    P([(118, 330), (132, 306), (192, 306), (206, 330)], (196, 214, 228))
    P([(132, 306), (148, 292), (176, 292), (192, 306)], (168, 188, 204))
    R(112, 380, 212, 404, (74, 140, 200))
    C(162, 392, 10, (255, 255, 255))
    # sleeping face: closed eyes, soft smile, tilted head
    face(162, 348, 14, size=0.9, sleepy=True)
    # Zzz floating up
    draw_z(228, 318, 14, (180, 210, 220))
    draw_z(252, 292, 18, (180, 210, 220))
    draw_z(280, 262, 23, (180, 210, 220))

    # ---- butter dish ----
    RR(268, 412, 362, 436, 6, (240, 196, 80))
    RR(276, 400, 354, 414, 6, (250, 214, 110))
    E(315, 424, 10, 5, (200, 150, 50))

    # ---- yoghurt cup ----
    P([(400, 436), (404, 408), (456, 408), (460, 436)], (226, 92, 128))
    RR(398, 402, 462, 412, 4, (244, 244, 244))
    C(430, 424, 8, (255, 255, 255))

    # ---- pickle jar (middle shelf, right) ----
    RR(690, 340, 800, 436, 12, (120, 150, 110), 0.55)
    RR(690, 340, 800, 436, 12, (90, 130, 90), 0.25)
    # pickles inside
    E(716, 396, 13, 34, (96, 140, 60))
    E(745, 400, 13, 30, (110, 156, 66))
    E(774, 396, 13, 34, (96, 140, 60))
    # one pickle sticking out, wide-eyed, watching the escape
    E(745, 330, 15, 30, (124, 172, 76))
    face(745, 326, 7, look=(-2, 2), size=0.6)
    # jar lid leaning beside it
    E(812, 428, 16, 6, (150, 150, 140))
    # cheese wedge
    P([(838, 436), (838, 392), (948, 436)], (244, 196, 60))
    P([(838, 392), (948, 436), (948, 420)], (250, 214, 96))
    C(872, 424, 6, (200, 150, 40))
    C(902, 414, 5, (200, 150, 40))
    C(918, 430, 4, (200, 150, 40))

    # ---- crisper drawer (bottom) ----
    # dark gap: drawer slightly open
    R(90, 556, 934, 576, (6, 16, 20))
    # carrot tops poking out of the gap
    for cx, lean in ((300, -8), (360, 6), (700, -4), (760, 8)):
        L(cx, 560, cx + lean, 522, (70, 150, 70), 5)
        L(cx, 560, cx - lean, 520, (96, 176, 80), 5)
        L(cx, 560, cx + lean // 2, 516, (60, 132, 60), 5)
    # carrots peeking over the drawer front
    E(330, 566, 16, 20, (240, 130, 50))
    face(330, 562, 7, look=(2, -3), size=0.6)
    E(730, 566, 16, 20, (240, 130, 50))
    face(730, 562, 7, look=(-2, -3), size=0.6)
    # drawer front + handle
    RR(90, 576, 934, 700, 10, (38, 74, 86))
    R(90, 576, 934, 586, (52, 96, 110), 0.9)
    RR(420, 620, 604, 646, 12, (24, 52, 62))
    R(448, 630, 576, 636, (120, 150, 160), 0.8)
    # one carrot leaning right out over the drawer edge, cheering the egg
    P([(646, 556), (672, 556), (662, 624), (654, 624)], (240, 130, 50))
    E(659, 550, 14, 15, (240, 130, 50))
    face(654, 548, 6, look=(0, -3), size=0.55)
    L(676, 580, 700, 560, (240, 130, 50), 5)
    C(700, 558, 5, (240, 130, 50))

    # ---- condensation dots on the back wall (subtle) ----
    for (x, y, r) in ((120, 120, 2), (180, 300, 2), (880, 300, 2),
                      (950, 180, 2), (90, 500, 2), (940, 520, 2),
                      (700, 120, 2), (330, 90, 2)):
        C(x, y, r, (200, 220, 225), 0.25)


def vignette(rgb):
    """Darken the corners of the final image slightly."""
    out = bytearray(rgb)
    cx, cy = W / 2, H / 2
    maxd = math.hypot(cx, cy)
    for y in range(H):
        for x in range(W):
            d = math.hypot(x - cx, y - cy) / maxd
            f = 1.0 - 0.22 * max(0.0, d - 0.55) / 0.45
            i = (y * W + x) * 3
            out[i] = int(out[i] * f)
            out[i + 1] = int(out[i + 1] * f)
            out[i + 2] = int(out[i + 2] * f)
    return bytes(out)


def main():
    global cv
    cv = Canvas(SW, SH)
    draw_scene()
    rgb = vignette(downsample(cv))
    png = encode_png(rgb, W, H)
    for outdir in ("/output", os.path.join(os.getcwd(), "output")):
        try:
            os.makedirs(outdir, exist_ok=True)
            path = os.path.join(outdir, "entry.png")
            with open(path, "wb") as f:
                f.write(png)
            print("wrote %s (%d bytes, %dx%d)" % (path, len(png), W, H))
            return 0
        except OSError as e:
            print("cannot write %s: %s" % (outdir, e), file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
