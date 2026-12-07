#!/usr/bin/env python3
"""
Astral Age Sprint: One Minute of Star Magic — video generator.

Everything in the video is drawn procedurally by this program (PIL + numpy):
an original hooded traveller, airbrushed nebula skies, chrome geometry,
glowing sigils, crystals. The score is synthesized from scratch in pure
Python (detuned-saw pads through an FFT lowpass, soft pluck arpeggio with
feedback delay, low drone).

Pipeline:
  duel  -> render 8 stills per palette variant (A/B/C) at half res, build
           one keyframes sheet per variant for the duel.
  full  -> render 8 stills at 1080x1920 for the winning variant, synth the
           score, build 8 slow push-in clips (zoompan), crossfade them
           (xfade 0.75s), mux AAC audio -> video.mp4, then build
           keyframes.jpg with the EXACT commands from competition.yaml.

Shots: 8 x ~8.27s clips, xfade 0.75s -> total ~60.88s. Sampling times
(i+0.5)*D/8 land within 0.35s of each shot's clean centre, far from fades.
"""
import argparse
import gc
import math
import os
import random
import struct
import subprocess
import sys
import wave

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

W, H = 1080, 1920
FPS = 30
CLIP_FRAMES = 248            # 8.2667 s per shot clip
XFADE = 0.75
N_SHOTS = 8
CLIP_DUR = CLIP_FRAMES / FPS
TOTAL_DUR = N_SHOTS * CLIP_DUR - (N_SHOTS - 1) * XFADE  # ~60.883 s

# ---------------------------------------------------------------- palettes
PALETTES = {
    "A": dict(
        name="violet-magenta nebula + gold chrome",
        sky=[(0.0, (24, 6, 52)), (0.45, (96, 18, 108)), (0.75, (48, 10, 74)), (1.0, (8, 3, 26))],
        neb=[(255, 46, 136), (150, 60, 255), (64, 190, 255)],
        accent=(255, 214, 96), accent2=(0, 229, 255), sigil=(0, 229, 255),
        chrome_light=(255, 232, 150), chrome_mid=(212, 175, 55), chrome_dark=(120, 85, 20),
        robe_top=(58, 32, 92), robe_bot=(22, 10, 40), ground=(16, 6, 34),
    ),
    "B": dict(
        name="teal-cyan deep space + silver chrome",
        sky=[(0.0, (4, 26, 48)), (0.45, (8, 74, 96)), (0.75, (6, 40, 70)), (1.0, (2, 8, 24))],
        neb=[(0, 229, 199), (0, 150, 255), (120, 80, 255)],
        accent=(150, 240, 255), accent2=(0, 255, 190), sigil=(0, 255, 190),
        chrome_light=(255, 255, 255), chrome_mid=(198, 210, 222), chrome_dark=(88, 100, 116),
        robe_top=(30, 52, 88), robe_bot=(10, 18, 40), ground=(6, 16, 32),
    ),
    "C": dict(
        name="rose-amber dawn nebula + copper chrome",
        sky=[(0.0, (52, 12, 34)), (0.45, (110, 34, 52)), (0.75, (74, 22, 44)), (1.0, (26, 6, 20))],
        neb=[(255, 122, 92), (255, 170, 60), (255, 80, 150)],
        accent=(255, 190, 110), accent2=(255, 120, 90), sigil=(255, 196, 110),
        chrome_light=(255, 196, 140), chrome_mid=(198, 122, 72), chrome_dark=(110, 60, 32),
        robe_top=(84, 36, 58), robe_bot=(38, 12, 30), ground=(32, 10, 24),
    ),
}


# ---------------------------------------------------------------- helpers
def mix(c1, c2, t):
    return tuple(int(round(a + (b - a) * t)) for a, b in zip(c1, c2))


def vertical_gradient(w, h, stops):
    pos = np.array([s[0] for s in stops], dtype=np.float32)
    cols = np.array([s[1] for s in stops], dtype=np.float32)
    y = np.linspace(0, 1, h, dtype=np.float32)
    arr = np.zeros((h, 3), dtype=np.float32)
    for c in range(3):
        arr[:, c] = np.interp(y, pos, cols[:, c])
    img = np.repeat(arr[:, None, :], w, axis=1)
    out = Image.fromarray(img.astype(np.uint8), "RGB")
    del arr, img
    return out


def nebula_clouds(w, h, pal, rng):
    sw, sh = max(8, w // 8), max(8, h // 8)
    layer = Image.new("RGB", (sw, sh), (0, 0, 0))
    d = ImageDraw.Draw(layer, "RGBA")
    for _ in range(48):
        x = rng.uniform(0, sw)
        y = rng.uniform(0, sh)
        r = rng.uniform(sw * 0.05, sw * 0.24)
        c = rng.choice(pal["neb"])
        d.ellipse([x - r, y - r * 0.7, x + r, y + r * 0.7],
                  fill=c + (rng.randint(26, 66),))
    layer = layer.filter(ImageFilter.GaussianBlur(max(2, sh * 0.05)))
    layer = layer.resize((w, h), Image.BICUBIC)
    return layer


def add_stars(img, rng, n=380):
    d = ImageDraw.Draw(img, "RGBA")
    w, h = img.size
    k = w / 1080.0
    for _ in range(n):
        x = rng.uniform(0, w)
        y = rng.uniform(0, h)
        r = rng.uniform(0.6, 2.1) * k
        b = rng.randint(150, 255)
        d.ellipse([x - r, y - r, x + r, y + r],
                  fill=(b, b, min(255, b + 18), rng.randint(170, 255)))
        if rng.random() < 0.05:
            L = r * 4.5
            d.line([x - L, y, x + L, y], fill=(255, 255, 255, 190), width=1)
            d.line([x, y - L, x, y + L], fill=(255, 255, 255, 190), width=1)
    return img


def screen_glow(img, draw_fn, blur):
    """Draw shapes on a black layer, blur, screen-blend onto img."""
    layer = Image.new("RGB", img.size, (0, 0, 0))
    d = ImageDraw.Draw(layer)
    draw_fn(d)
    layer = layer.filter(ImageFilter.GaussianBlur(blur))
    out = ImageChops.screen(img, layer)
    layer.close()
    return out


def poly_gradient(img, poly, c_top, c_bot):
    """Fill polygon with a vertical gradient (c_top -> c_bot)."""
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    x0, x1 = int(min(xs)), int(max(xs)) + 1
    y0, y1 = int(min(ys)), int(max(ys)) + 1
    if x1 <= x0 or y1 <= y0:
        return
    grad = vertical_gradient(x1 - x0, y1 - y0, [(0.0, c_top), (1.0, c_bot)])
    mask = Image.new("L", (x1 - x0, y1 - y0), 0)
    md = ImageDraw.Draw(mask)
    md.polygon([(x - x0, y - y0) for x, y in poly], fill=255)
    img.paste(grad, (x0, y0), mask)
    grad.close()
    mask.close()


def radial_glow_disc(img, cx, cy, r, color, core_frac=0.25):
    """Soft radial glow disc, numpy falloff, screen-blended."""
    x0, y0 = int(cx - r), int(cy - r)
    x1, y1 = int(cx + r), int(cy + r)
    x0c, y0c = max(0, x0), max(0, y0)
    x1c, y1c = min(img.size[0], x1), min(img.size[1], y1)
    if x1c <= x0c or y1c <= y0c:
        return img
    yy, xx = np.mgrid[y0c - cy:y1c - cy, x0c - cx:x1c - cx].astype(np.float32)
    dist = np.sqrt(xx * xx + yy * yy) / r
    fall = np.clip(1.0 - dist, 0, 1) ** 2.2
    core = np.clip(1.0 - dist / core_frac, 0, 1)
    glow_arr = np.zeros((y1c - y0c, x1c - x0c, 3), dtype=np.float32)
    for c in range(3):
        glow_arr[:, :, c] = color[c] * (fall * 0.85 + core * 0.9)
    base = np.asarray(img.crop((x0c, y0c, x1c, y1c))).astype(np.float32)
    merged = 255.0 - (255.0 - base) * (255.0 - glow_arr) / 255.0
    img.paste(Image.fromarray(np.clip(merged, 0, 255).astype(np.uint8), "RGB"),
              (x0c, y0c))
    return img


def draw_sigil(img, cx, cy, r, color, rng, glow_blur=None):
    """Glowing rune circle: rings, rune ticks, inner 8-point star."""
    if glow_blur is None:
        glow_blur = max(6, int(r * 0.12))

    def _glow(d):
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=color, width=max(3, int(r * 0.05)))
        d.ellipse([cx - r * 0.72, cy - r * 0.72, cx + r * 0.72, cy + r * 0.72],
                  outline=color, width=max(2, int(r * 0.03)))
        for i in range(24):
            a = i * math.pi / 12 + 0.13
            x1 = cx + math.cos(a) * r * 0.78
            y1 = cy + math.sin(a) * r * 0.78
            x2 = cx + math.cos(a) * r * 0.94
            y2 = cy + math.sin(a) * r * 0.94
            d.line([x1, y1, x2, y2], fill=color, width=max(2, int(r * 0.03)))
        pts = []
        for i in range(16):
            rr = r * 0.55 if i % 2 == 0 else r * 0.22
            a = i * math.pi / 8 - math.pi / 2
            pts.append((cx + math.cos(a) * rr, cy + math.sin(a) * rr))
        d.polygon(pts, outline=color)
        d.ellipse([cx - r * 0.08, cy - r * 0.08, cx + r * 0.08, cy + r * 0.08], fill=color)

    img = screen_glow(img, _glow, glow_blur)
    d = ImageDraw.Draw(img)
    _glow(d)
    return img


def draw_planet(img, cx, cy, r, pal, rng):
    """Banded planet with a chrome ring (back half, disc, front half)."""
    d = ImageDraw.Draw(img, "RGBA")
    k = img.size[0] / 1080.0
    # ring, back half
    d.ellipse([cx - r * 1.9, cy - r * 0.42, cx + r * 1.9, cy + r * 0.42],
              outline=pal["chrome_light"] + (200,), width=max(3, int(7 * k)))
    # disc: vertical bands
    bands = [mix(pal["neb"][0], pal["sky"][0][1], 0.25),
             mix(pal["neb"][1], pal["sky"][0][1], 0.35),
             mix(pal["accent"], pal["sky"][0][1], 0.30),
             mix(pal["neb"][2], pal["sky"][0][1], 0.30)]
    for i in range(9):
        y0 = cy - r + i * (2 * r / 9)
        y1 = cy - r + (i + 1) * (2 * r / 9)
        c = bands[i % len(bands)]
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=None)
        # clip band to disc via mask
        mask = Image.new("L", img.size, 0)
        md = ImageDraw.Draw(mask)
        md.ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
        band = Image.new("RGB", img.size, c)
        bd = ImageDraw.Draw(band)
        bd.rectangle([cx - r, y0, cx + r, y1], fill=c)
        img.paste(band, (0, 0), mask)
        band.close()
        mask.close()
    # terminator shadow (right side dark)
    sh = Image.new("L", img.size, 0)
    sd = ImageDraw.Draw(sh)
    sd.ellipse([cx - r * 0.2, cy - r, cx + r * 1.1, cy + r], fill=110)
    black = Image.new("RGB", img.size, (0, 0, 0))
    img.paste(black, (0, 0), sh)
    black.close()
    sh.close()
    # ring, front half (lower arc)
    d = ImageDraw.Draw(img, "RGBA")
    d.arc([cx - r * 1.9, cy - r * 0.42, cx + r * 1.9, cy + r * 0.42],
          start=8, end=172, fill=pal["chrome_light"] + (230,), width=max(3, int(8 * k)))
    # highlight
    d.ellipse([cx - r * 0.55, cy - r * 0.75, cx - r * 0.05, cy - r * 0.25],
              fill=(255, 255, 255, 70))
    return img


def draw_crystal(img, cx, base_y, wdt, hgt, pal, rng):
    """One glowing shard: gradient faces, bright edge, base glow."""
    pts = [(cx - wdt * 0.5, base_y), (cx - wdt * 0.28, base_y - hgt * 0.72),
           (cx, base_y - hgt), (cx + wdt * 0.30, base_y - hgt * 0.66),
           (cx + wdt * 0.5, base_y)]
    poly_gradient(img, pts, mix(pal["accent2"], (255, 255, 255), 0.35),
                  mix(pal["neb"][1], (0, 0, 0), 0.45))
    d = ImageDraw.Draw(img, "RGBA")
    d.line([pts[1], pts[2], pts[3]], fill=(255, 255, 255, 220),
           width=max(2, int(wdt * 0.04)))
    d.line([pts[0], pts[1]], fill=pal["accent2"] + (160,), width=max(2, int(wdt * 0.03)))

    def _g(dd):
        dd.polygon(pts, fill=pal["accent2"])
    return screen_glow(img, _g, max(8, int(wdt * 0.35)))


def draw_pyramid(img, cx, base_y, wdt, hgt, pal):
    """Chrome pyramid: two gradient faces + bright apex edge + flare."""
    apex = (cx, base_y - hgt)
    left = [(cx - wdt * 0.5, base_y), apex, (cx, base_y)]
    right = [apex, (cx + wdt * 0.5, base_y), (cx, base_y)]
    poly_gradient(img, left, mix(pal["chrome_dark"], pal["chrome_mid"], 0.25), pal["chrome_dark"])
    poly_gradient(img, right, pal["chrome_light"], pal["chrome_mid"])
    d = ImageDraw.Draw(img, "RGBA")
    d.line([(cx - wdt * 0.5, base_y), apex], fill=(255, 255, 255, 200), width=3)
    d.line([apex, (cx + wdt * 0.5, base_y)], fill=(255, 255, 255, 230), width=3)
    d.line([(cx - wdt * 0.5, base_y), (cx + wdt * 0.5, base_y)],
           fill=pal["chrome_dark"], width=4)
    img = radial_glow_disc(img, cx, base_y - hgt, wdt * 0.30, pal["accent"], 0.2)
    return img


def draw_traveller(img, cx, feet_y, h, pal, staff="side", flip=False):
    """The one hooded traveller, same design in every shot.

    Dark violet hooded robe, glowing cyan/warm sigil on the chest, wooden
    staff topped with a crystal orb, face in shadow with two glowing eyes.
    h = total height in px, feet_y = y of the feet, cx = centre x.
    """
    s = h / 1000.0
    d = ImageDraw.Draw(img, "RGBA")
    fx = -1 if flip else 1
    shoulder_y = feet_y - h * 0.80
    # --- robe (wavy hem), gradient fill
    hem = []
    n = 9
    for i in range(n + 1):
        t = i / n
        x = cx - h * 0.17 + t * h * 0.34
        y = feet_y - h * 0.02 * math.sin(t * math.pi * 3.0)
        hem.append((x, y))
    robe = ([(cx - h * 0.155, shoulder_y), (cx + h * 0.155, shoulder_y)]
            + list(reversed(hem)))
    poly_gradient(img, robe, pal["robe_top"], pal["robe_bot"])
    d = ImageDraw.Draw(img, "RGBA")
    # fold lines
    for t in (0.32, 0.5, 0.68):
        x_top = cx - h * 0.10 + t * h * 0.20
        x_bot = cx - h * 0.155 + t * h * 0.31
        d.line([x_top, shoulder_y + h * 0.06, x_bot, feet_y - h * 0.03],
               fill=(255, 255, 255, 26), width=max(2, int(3 * s)))
    # rim light on one side
    d.line([(cx + h * 0.155, shoulder_y), (cx + h * 0.17, feet_y - h * 0.02)],
           fill=mix(pal["accent"], (255, 255, 255), 0.4) + (150,), width=max(2, int(4 * s)))
    # --- hood + shadowed face
    hood_cx, hood_cy = cx, feet_y - h * 0.88
    hood_r = h * 0.135
    d.ellipse([hood_cx - hood_r, hood_cy - hood_r * 1.05,
               hood_cx + hood_r, hood_cy + hood_r * 0.95],
              fill=mix(pal["robe_top"], (0, 0, 0), 0.25))
    d.polygon([(hood_cx - hood_r * 0.7, hood_cy - hood_r * 0.4),
               (hood_cx, hood_cy - hood_r * 1.55),
               (hood_cx + hood_r * 0.7, hood_cy - hood_r * 0.4)],
              fill=mix(pal["robe_top"], (0, 0, 0), 0.25))
    face_r = h * 0.088
    d.ellipse([hood_cx - face_r, hood_cy - face_r * 0.82,
               hood_cx + face_r, hood_cy + face_r * 0.9], fill=(5, 3, 10))
    # --- staff
    hand_x = cx + fx * h * 0.20
    hand_y = feet_y - h * 0.52
    if staff == "raised":
        top_x, top_y = cx + fx * h * 0.30, feet_y - h * 1.06
    else:
        top_x, top_y = cx + fx * h * 0.24, feet_y - h * 0.98
    d.line([hand_x, hand_y + h * 0.42, top_x, top_y],
           fill=(107, 74, 47), width=max(3, int(7 * s)))
    d.line([hand_x, hand_y + h * 0.42, top_x, top_y],
           fill=(150, 110, 70), width=max(1, int(2 * s)))
    # arm to staff
    d.line([(cx + fx * h * 0.10, shoulder_y + h * 0.10), (hand_x, hand_y)],
           fill=pal["robe_top"], width=max(4, int(16 * s)))
    orb_r = h * 0.052
    # --- glow pass: eyes, chest sigil, orb
    eye_y = hood_cy - h * 0.01
    eye_dx = h * 0.038
    sig_cx, sig_cy, sig_r = cx, feet_y - h * 0.60, h * 0.042

    def _glow(dd):
        dd.ellipse([hood_cx - eye_dx - h * 0.016, eye_y - h * 0.010,
                    hood_cx - eye_dx + h * 0.016, eye_y + h * 0.010], fill=pal["sigil"])
        dd.ellipse([hood_cx + eye_dx - h * 0.016, eye_y - h * 0.010,
                    hood_cx + eye_dx + h * 0.016, eye_y + h * 0.010], fill=pal["sigil"])
        dd.ellipse([sig_cx - sig_r, sig_cy - sig_r, sig_cx + sig_r, sig_cy + sig_r],
                   outline=pal["sigil"], width=max(2, int(3 * s)))
        dd.ellipse([top_x - orb_r, top_y - orb_r, top_x + orb_r, top_y + orb_r],
                   fill=pal["accent"])

    img = screen_glow(img, _glow, max(6, int(h * 0.03)))
    d = ImageDraw.Draw(img, "RGBA")
    # crisp eyes
    for ex in (hood_cx - eye_dx, hood_cx + eye_dx):
        d.ellipse([ex - h * 0.013, eye_y - h * 0.008, ex + h * 0.013, eye_y + h * 0.008],
                  fill=(255, 255, 255))
        d.ellipse([ex - h * 0.008, eye_y - h * 0.005, ex + h * 0.008, eye_y + h * 0.005],
                  fill=pal["sigil"])
    # crisp chest sigil: circle + 4-point star
    d.ellipse([sig_cx - sig_r, sig_cy - sig_r, sig_cx + sig_r, sig_cy + sig_r],
              outline=pal["sigil"], width=max(2, int(3 * s)))
    star = []
    for i in range(8):
        rr = sig_r * 0.7 if i % 2 == 0 else sig_r * 0.22
        a = i * math.pi / 4 - math.pi / 2
        star.append((sig_cx + math.cos(a) * rr, sig_cy + math.sin(a) * rr))
    d.polygon(star, fill=pal["sigil"])
    # crisp orb: bright core + white centre
    d.ellipse([top_x - orb_r, top_y - orb_r, top_x + orb_r, top_y + orb_r],
              fill=pal["accent"])
    d.ellipse([top_x - orb_r * 0.45, top_y - orb_r * 0.45,
               top_x + orb_r * 0.45, top_y + orb_r * 0.45], fill=(255, 255, 255))
    return img


def ground_ridge(img, y, pal, rng):
    """Dark ridge / floating rock silhouette with a lit top edge."""
    w, h = img.size
    pts = [(0, h), (0, y + rng.uniform(20, 90) * h / 1920),
           (w * 0.22, y - 40 * h / 1920), (w * 0.48, y + 10 * h / 1920),
           (w * 0.72, y - 60 * h / 1920), (w, y + 30 * h / 1920), (w, h)]
    d = ImageDraw.Draw(img, "RGBA")
    d.polygon(pts, fill=pal["ground"])
    d.line(pts[1:-1], fill=mix(pal["accent"], (255, 255, 255), 0.3) + (170,),
           width=3, joint="curve")
    return img


# ---------------------------------------------------------------- shots
def base_sky(w, h, pal, seed):
    rng = random.Random(seed)
    img = vertical_gradient(w, h, pal["sky"])
    clouds = nebula_clouds(w, h, pal, rng)
    img = ImageChops.screen(img, clouds)
    clouds.close()
    img = Image.blend(img, ImageChops.screen(img, clouds) if False else img, 0)
    img = add_stars(img, rng, n=int(380 * (w * h) / (1080 * 1920)))
    return img, rng


def shot_0(img, pal, rng, w, h):
    # Opening hook: traveller close-up, giant sigil halo behind the hood.
    img = draw_sigil(img, w * 0.5, h * 0.30, w * 0.34, pal["sigil"], rng)
    img = radial_glow_disc(img, w * 0.5, h * 0.30, w * 0.30, pal["neb"][0], 0.3)
    img = ground_ridge(img, h * 0.86, pal, rng)
    img = draw_traveller(img, w * 0.5, h * 0.88, h * 0.62, pal, staff="side")
    return img


def shot_1(img, pal, rng, w, h):
    # Wide: traveller small on a chrome ridge, ringed planet above.
    img = draw_planet(img, w * 0.72, h * 0.20, w * 0.16, pal, rng)
    img = radial_glow_disc(img, w * 0.72, h * 0.20, w * 0.30, pal["neb"][1], 0.25)
    img = ground_ridge(img, h * 0.68, pal, rng)
    img = draw_traveller(img, w * 0.30, h * 0.70, h * 0.30, pal, staff="side")
    return img


def shot_2(img, pal, rng, w, h):
    # The sigil portal opens in the sky; traveller reaches up, staff raised.
    img = draw_sigil(img, w * 0.5, h * 0.30, w * 0.40, pal["sigil"], rng)
    img = radial_glow_disc(img, w * 0.5, h * 0.30, w * 0.34, pal["accent2"], 0.3)
    d = ImageDraw.Draw(img, "RGBA")
    d.line([(w * 0.5, h * 0.62), (w * 0.5, h * 0.30)],
           fill=pal["accent2"] + (120,), width=6)
    img = ground_ridge(img, h * 0.84, pal, rng)
    img = draw_traveller(img, w * 0.5, h * 0.86, h * 0.42, pal, staff="raised")
    return img


def shot_3(img, pal, rng, w, h):
    # Crystal field: traveller walks between glowing shards.
    img = ground_ridge(img, h * 0.80, pal, rng)
    for (fx, fw, fh) in [(0.12, 0.16, 0.30), (0.82, 0.20, 0.42), (0.66, 0.11, 0.22),
                         (0.30, 0.09, 0.18), (0.94, 0.10, 0.20)]:
        img = draw_crystal(img, w * fx, h * 0.82, w * fw, h * fh, pal, rng)
    img = draw_traveller(img, w * 0.48, h * 0.84, h * 0.36, pal, staff="side", flip=True)
    return img


def shot_4(img, pal, rng, w, h):
    # Chrome pyramid with lens flare; traveller silhouetted at its base.
    img = radial_glow_disc(img, w * 0.5, h * 0.34, w * 0.42, pal["neb"][2], 0.22)
    img = draw_pyramid(img, w * 0.5, h * 0.72, w * 0.78, h * 0.42, pal)
    img = ground_ridge(img, h * 0.72, pal, rng)
    img = draw_traveller(img, w * 0.24, h * 0.74, h * 0.24, pal, staff="side")
    return img


def shot_5(img, pal, rng, w, h):
    # Orb burst: staff orb flares, rays and sparks everywhere.
    cx, cy = w * 0.5, h * 0.42
    img = radial_glow_disc(img, cx, cy, w * 0.52, pal["accent"], 0.18)
    d = ImageDraw.Draw(img, "RGBA")
    for i in range(14):
        a = i * math.pi / 7 + 0.11
        x2 = cx + math.cos(a) * w * 0.48
        y2 = cy + math.sin(a) * w * 0.48
        d.line([cx, cy, x2, y2], fill=pal["accent"] + (70,), width=4)
    for _ in range(60):
        a = rng.uniform(0, math.tau)
        rr = rng.uniform(0.05, 0.46) * w
        x, y = cx + math.cos(a) * rr, cy + math.sin(a) * rr * 1.4
        r = rng.uniform(2, 6) * w / 1080
        d.ellipse([x - r, y - r, x + r, y + r], fill=pal["accent"] + (220,))
    img = ground_ridge(img, h * 0.85, pal, rng)
    img = draw_traveller(img, w * 0.5, h * 0.87, h * 0.52, pal, staff="raised")
    return img


def shot_6(img, pal, rng, w, h):
    # Star bridge: traveller crosses a bridge of light toward a glowing gate.
    d = ImageDraw.Draw(img, "RGBA")
    # gate: a circular portal ring with a bright core
    gx, gy = w * 0.74, h * 0.22
    img = radial_glow_disc(img, gx, gy, w * 0.30, pal["accent2"], 0.25)
    d = ImageDraw.Draw(img, "RGBA")
    gr = w * 0.11
    d.ellipse([gx - gr, gy - gr, gx + gr, gy + gr],
              outline=pal["accent"] + (255,), width=7)
    d.ellipse([gx - gr * 0.62, gy - gr * 0.62, gx + gr * 0.62, gy + gr * 0.62],
              outline=pal["accent2"] + (220,), width=4)
    d.ellipse([gx - gr * 0.30, gy - gr * 0.30, gx + gr * 0.30, gy + gr * 0.30],
              fill=(255, 255, 255, 235))
    # bridge dots from bottom-left to the gate
    x0, y0 = w * 0.08, h * 0.94
    for i in range(26):
        t = i / 25
        x = x0 + (gx - x0) * t
        y = y0 + (gy - y0) * t + math.sin(t * math.pi) * h * 0.03
        r = (3 + 9 * (1 - t)) * w / 1080
        d.ellipse([x - r, y - r, x + r, y + r], fill=pal["accent"] + (230,))
    img = screen_glow(img, lambda dd: dd.line(
        [x0, y0, gx, gy], fill=pal["accent"], width=4), 10)
    img = draw_traveller(img, w * 0.34, h * 0.80, h * 0.34, pal, staff="side")
    return img


def shot_7(img, pal, rng, w, h):
    # Finale: traveller returns before the great portal sun, orb raised.
    img = radial_glow_disc(img, w * 0.5, h * 0.30, w * 0.46, pal["accent"], 0.22)
    img = draw_sigil(img, w * 0.5, h * 0.30, w * 0.30, pal["sigil"], rng)
    d = ImageDraw.Draw(img, "RGBA")
    d.ellipse([w * 0.5 - w * 0.13, h * 0.30 - w * 0.13,
               w * 0.5 + w * 0.13, h * 0.30 + w * 0.13],
              fill=(255, 255, 255, 235))
    img = ground_ridge(img, h * 0.86, pal, rng)
    img = draw_traveller(img, w * 0.5, h * 0.88, h * 0.58, pal, staff="raised")
    return img


SHOTS = [shot_0, shot_1, shot_2, shot_3, shot_4, shot_5, shot_6, shot_7]


def render_still(variant, shot_idx, w, h, seed_base=1000):
    pal = PALETTES[variant]
    img, rng = base_sky(w, h, pal, seed_base + shot_idx * 17 + ord(variant))
    img = SHOTS[shot_idx](img, pal, rng, w, h)
    # gentle vignette
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    dx = (xx / w - 0.5) * 2
    dy = (yy / h - 0.5) * 2
    vig = 1.0 - 0.22 * np.clip(dx * dx + dy * dy - 0.35, 0, 1)
    arr = np.asarray(img).astype(np.float32) * vig[:, :, None]
    out = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")
    img.close()
    del arr, vig, xx, yy, dx, dy
    gc.collect()
    return out


# ---------------------------------------------------------------- audio
def synth_audio(path, duration=60.9, sr=44100):
    """Original synth score: detuned-saw pads (FFT lowpass), soft pluck
    arpeggio with feedback delay, low drone. No samples, no borrowed music."""
    rng = random.Random(42)
    n = int(duration * sr)
    # chord roots: Cmaj9 -> Am9 -> Fmaj9 -> Gadd9
    chords = [
        [130.81, 164.81, 196.00, 246.94, 293.66],
        [110.00, 130.81, 164.81, 196.00, 246.94],
        [87.31, 110.00, 130.81, 164.81, 196.00],
        [98.00, 123.47, 146.83, 220.00, 293.66],
    ]
    chord_len = duration / 4.0
    mix = np.zeros(n, dtype=np.float32)

    def fft_lowpass(x, cutoff):
        X = np.fft.rfft(x)
        freqs = np.fft.rfftfreq(len(x), 1 / sr)
        gain = 1.0 / (1.0 + (freqs / cutoff) ** 4)
        return np.fft.irfft(X * gain, len(x)).astype(np.float32)

    def saw(freq, length):
        phase = np.cumsum(np.full(length, freq / sr, dtype=np.float32))
        return (2.0 * (phase % 1.0) - 1.0).astype(np.float32)

    # --- pads, one block per chord with attack/release crossfades
    block = int(chord_len * sr)
    for ci, freqs in enumerate(chords):
        sig = np.zeros(block, dtype=np.float32)
        for f in freqs:
            sig += saw(f * 1.0022, block) * 0.5
            sig += saw(f * 0.9978, block) * 0.5
        sig /= len(freqs)
        sig = fft_lowpass(sig, 1150.0)
        t = np.arange(block, dtype=np.float32) / sr
        att = np.clip(t / 2.5, 0, 1)
        rel = np.clip((chord_len - t) / 2.5, 0, 1)
        env = np.minimum(att, rel) ** 1.5
        sig *= env * 0.42
        start = int(ci * chord_len * sr)
        end = min(n, start + block)
        mix[start:end] += sig[:end - start]
        del sig, env
    # --- pluck arpeggio (pentatonic over the chords), delay feedback
    penta = [523.25, 587.33, 659.25, 783.99, 880.00, 1046.50, 1174.66, 1318.51]
    arp = np.zeros(n, dtype=np.float32)
    step = 0.5
    tt = 0.75
    i = 0
    while tt < duration - 1.0:
        f = penta[(i * 5 + (i // 8)) % len(penta)]
        L = int(0.9 * sr)
        idx = np.arange(L, dtype=np.float32) / sr
        pluck = (np.sin(2 * np.pi * f * idx)
                 + 0.4 * np.sin(2 * np.pi * f * 2 * idx)
                 + 0.15 * np.sin(2 * np.pi * f * 3 * idx))
        pluck *= np.exp(-idx * 4.5) * 0.16
        s0 = int(tt * sr)
        arp[s0:s0 + L] += pluck[:max(0, min(L, n - s0))]
        tt += step
        i += 1
    # feedback delay: 0.375 s, fb 0.35, two taps
    for delay_s, g in ((0.375, 0.35), (0.75, 0.12)):
        d0 = int(delay_s * sr)
        arp[d0:] += arp[:-d0] * g
    mix += arp
    del arp
    # --- low drone with slow swell
    t = np.arange(n, dtype=np.float32) / sr
    drone = (np.sin(2 * np.pi * 55.0 * t) * 0.5
             + np.sin(2 * np.pi * 82.41 * t) * 0.3)
    drone *= (0.55 + 0.45 * np.sin(2 * np.pi * t / duration * 2)) * 0.16
    mix += drone.astype(np.float32)
    del drone, t
    # --- soft clip + normalize, stereo widen (8 ms delay on right)
    mix = np.tanh(mix * 1.4)
    peak = np.max(np.abs(mix))
    mix *= (0.86 / max(peak, 1e-6))
    dly = int(0.008 * sr)
    right = np.roll(mix, dly)
    right[:dly] = 0
    stereo = np.stack([mix, right], axis=1)
    pcm = (np.clip(stereo, -1, 1) * 32767).astype(np.int16)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    print(f"audio: {path} {duration:.2f}s sr={sr}")
    return path


# ---------------------------------------------------------------- ffmpeg
def run(cmd, cwd=None):
    print("+", " ".join(cmd))
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout[-2000:])
        print(r.stderr[-3000:])
        raise SystemExit(f"command failed ({r.returncode}): {cmd[0]}")
    return r


def build_sheet(stills_dir, out_path):
    """EXACT tile command from competition.yaml (still-*.png -> keyframes)."""
    run(["ffmpeg", "-v", "error", "-y", "-i", "still-%d.png",
         "-vf", "tile=4x2:padding=4:color=black",
         "-frames:v", "1", "-q:v", "3", out_path], cwd=stills_dir)


def extract_stills(video_path, workdir):
    """EXACT still-extraction loop from competition.yaml."""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                        "format=duration", "-of", "csv=p=0", video_path],
                       capture_output=True, text=True)
    dur = r.stdout.strip()
    for i in range(8):
        t = subprocess.run(["awk", "-v", f"i={i}", "-v", f"d={dur}",
                            "BEGIN { printf \"%.3f\", (i + 0.5) * d / 8 }"],
                           capture_output=True, text=True).stdout.strip()
        run(["ffmpeg", "-v", "error", "-y", "-ss", t, "-i", video_path,
             "-frames:v", "1",
             "-vf", "scale=248:441:force_original_aspect_ratio=decrease,"
                    "pad=248:441:(ow-iw)/2:(oh-ih)/2:black",
             f"still-{i}.png"], cwd=workdir)


def build_video(stills_dir, audio_path, out_path):
    clips = []
    for k in range(N_SHOTS):
        clip = os.path.join(stills_dir, f"clip-{k}.mp4")
        run(["ffmpeg", "-v", "error", "-y", "-loop", "1",
             "-i", os.path.join(stills_dir, f"still-{k}.png"),
             "-vf", "zoompan=z='1+0.00045*on':x='iw/2-(iw/zoom/2)':"
                    "y='ih/2-(ih/zoom/2)':"
                    f"d={CLIP_FRAMES}:s={W}x{H}:fps={FPS}",
             "-frames:v", str(CLIP_FRAMES),
             "-c:v", "libx264", "-pix_fmt", "yuv420p",
             "-preset", "medium", "-crf", "18", clip])
        clips.append(clip)
    inputs = []
    for c in clips:
        inputs += ["-i", c]
    inputs += ["-i", audio_path]
    fc = []
    prev = "0:v"
    for j in range(1, N_SHOTS):
        off = (j) * (CLIP_DUR - XFADE)
        out = f"x{j}" if j < N_SHOTS - 1 else "vout"
        fc.append(f"[{prev}][{j}:v]xfade=transition=fade:duration={XFADE}:"
                  f"offset={off:.3f}[{out}]")
        prev = out
    run(["ffmpeg", "-v", "error", "-y"] + inputs +
        ["-filter_complex", ";".join(fc),
         "-map", "[vout]", "-map", f"{N_SHOTS}:a",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(FPS),
         "-preset", "medium", "-crf", "18",
         "-c:a", "aac", "-b:a", "160k",
         "-movflags", "+faststart", "-shortest", out_path])
    return out_path


# ---------------------------------------------------------------- modes
def cmd_duel(args):
    base = args.workdir
    os.makedirs(base, exist_ok=True)
    for variant in ("A", "B", "C"):
        vdir = os.path.join(base, f"duel-{variant}")
        os.makedirs(vdir, exist_ok=True)
        for k in range(N_SHOTS):
            img = render_still(variant, k, 540, 960)
            img.save(os.path.join(vdir, f"still-{k}.png"))
            img.close()
            print(f"duel {variant} shot {k} done")
        build_sheet(vdir, os.path.join(base, f"sheet-{variant}.jpg"))
        print(f"sheet {variant}: {os.path.join(base, f'sheet-{variant}.jpg')}")


def cmd_full(args):
    variant = args.variant
    entry = args.entry
    work = os.path.join(args.workdir, f"full-{variant}")
    os.makedirs(work, exist_ok=True)
    os.makedirs(entry, exist_ok=True)
    for k in range(N_SHOTS):
        img = render_still(variant, k, W, H)
        img.save(os.path.join(work, f"still-{k}.png"))
        img.close()
        print(f"full {variant} shot {k} done")
    audio = os.path.join(work, "score.wav")
    synth_audio(audio, duration=TOTAL_DUR + 0.05)
    video = os.path.join(entry, "video.mp4")
    build_video(work, audio, video)
    # keyframes with the EXACT competition commands, inside the entry dir
    extract_stills(video, entry)
    build_sheet(entry, os.path.join(entry, "keyframes.jpg"))
    # the still-*.png files must NOT ship in the repo
    for i in range(N_SHOTS):
        os.remove(os.path.join(entry, f"still-{i}.png"))
    print(f"video: {video}")
    print(f"keyframes: {os.path.join(entry, 'keyframes.jpg')}")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("duel")
    d.add_argument("--workdir", default="/tmp/astral")
    f = sub.add_parser("full")
    f.add_argument("--variant", required=True, choices=["A", "B", "C"])
    f.add_argument("--entry", default=os.path.expanduser("~/workspace/makefun/entry-astral-age"))
    f.add_argument("--workdir", default="/tmp/astral")
    args = ap.parse_args()
    if args.cmd == "duel":
        cmd_duel(args)
    else:
        cmd_full(args)


if __name__ == "__main__":
    main()
