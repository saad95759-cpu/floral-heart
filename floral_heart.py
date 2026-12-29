#!/usr/bin/env python3
"""
Floral Heart — Procedural 3D Spider Lily Heart & Infinite Loop Animation
========================================================================
A 3D anatomical heart sculpted from thousands of crimson, violet and pearl
spider lilies, crowned by a bioluminescent electric-blue spider lily whose
filaments fan out over the aorta opening.  The camera falls into that opening,
travels the aortic bore into the dark chamber inside the heart, and finds the
next, smaller heart waiting there — the loop closes on itself.

Requirements:
    pip install pygame numpy

Run live preview (9:16 window):
    python floral_heart.py

Export a 1080x1920 30fps MP4 (requires ffmpeg in PATH):
    python floral_heart.py --export --fps 30

Custom export options:
    python floral_heart.py --export --width 1080 --height 1920 --fps 30 --loops 2 --out floral_heart.mp4

Controls (in live preview):
    SPACE  : Pause / Resume
    R      : Restart loop
    S      : Save PNG screenshot
    ESC/Q  : Quit
"""

import argparse
import bisect
import math
import zlib
import os
import re
import subprocess
import sys
import numpy as np
import pygame


# =============================================================================
# 1. POETIC CODE OVERLAY (Edit or add your own lines freely!)
# =============================================================================
POETIC_CODE = [
    "# ---- a heart is a few rooms and a few roads",
    "def heart(p):",
    "    return smooth_union(left_room(p), right_room(p),",
    "                        aorta(p), lungs(p), veins(p))",
    "",
    "# ---- and every inch of it is a spider lily",
    "for p in on_the_skin_of(heart, 5736):",
    "    n = normal(heart, p)",
    "    lily(p, facing=n, color=RED * max(0, n @ light))",
    "",
    "for road in roads(from_=aorta, to=tip):",
    "    vein(road)                     # they split 188 times",
    "",
    "# ---- lub, dub, sixty times a minute",
    "def beat(t):",
    "    return pulse(t - 0.12) + 0.5 * pulse(t - 0.36)",
    "",
    "# ---- what is inside",
    "def inside(depth):",
    "    only = lily(color=BLUE)        # one flower, in the dark",
    "    only.root = lambda: heart(depth + 1)",
    "    return only                    # smaller, by 1 / 24",
    "",
    "# ---- every memory leaves a glow along the dark",
    "def remember(name, forever=True):",
    "    for petal in bloom(count=5736, tint=VIOLET):",
    "        petal.turn_toward(light_of(name))",
    "    return echo(name, silence=False)",
    "",
    "# ---- even if the universe folds into quiet",
    "def survive(darkness):",
    "    if you in my_heart:",
    "        return keep_burning(color=BLUE, rate=beat)",
    "    return wait_in_the_void(until=you.return_)",
    "",
    "# I looked inside my heart to see why it beats.",
    "# It only beats because you are in it.",
    "# And even in an infinite loop of lifetimes,",
    "# every road inside me still leads back to you.",
    "",
    "while True:",
    "    camera.fall(into=aorta)",
    "    heart = inside(heart).root()",
    "    remember(you, forever=True)",
    "    heart.beat(t)",
    "",
]


# =============================================================================
# 2. MATH & EASING UTILITIES
# =============================================================================
def clamp(x, lo=0.0, hi=1.0):
    return lo if x < lo else (hi if x > hi else x)


def smoothstep(edge0, edge1, x):
    t = clamp((x - edge0) / (edge1 - edge0 + 1e-9), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def lerp(a, b, t):
    return a + (b - a) * t


def heartbeat_signal(t_sec, bpm=58.0):
    """Realistic dual-peak lub-dub cardiac pulse."""
    period = 60.0 / bpm
    p = (t_sec % period) / period
    lub = math.exp(-((p - 0.12) / 0.05) ** 2)
    dub = 0.55 * math.exp(-((p - 0.30) / 0.06) ** 2)
    return lub + dub


def rot_x(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]], dtype=np.float32)


def rot_y(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]], dtype=np.float32)


def rot_z(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], dtype=np.float32)


def smin(a, b, k):
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0.0, 1.0)
    return b * (1.0 - h) + a * h - k * h * (1.0 - h)


# =============================================================================
# 3. PROCEDURAL SPIDER LILY SPRITES
# =============================================================================
# (core, petal, rim, stamen-tip)
LILY_PALETTES = {
    "red_vivid": ((88, 4, 10), (168, 18, 34), (226, 62, 78), (255, 186, 110)),
    "red_deep": ((64, 3, 8), (124, 12, 26), (188, 38, 56), (248, 176, 100)),
    "red_dark": ((42, 2, 6), (84, 8, 20), (146, 24, 42), (232, 160, 90)),
    "violet": ((38, 10, 62), (78, 32, 128), (132, 78, 200), (240, 210, 255)),
    "plum": ((48, 8, 44), (96, 24, 92), (156, 58, 146), (250, 190, 235)),
    "pearl": ((66, 70, 80), (132, 140, 156), (204, 212, 228), (255, 255, 255)),
    "gold": ((52, 38, 8), (112, 84, 20), (176, 138, 48), (255, 232, 160)),
}
FAMILIES = ["red_vivid", "red_deep", "red_dark", "violet", "plum", "pearl", "gold"]
FAM_INDEX = {n: i for i, n in enumerate(FAMILIES)}


def create_spider_lily_sprite(size, family, seed=0):
    """One spider lily.  Small sizes get a chunky lobed blossom that survives
    being twenty pixels wide; large sizes get the full recurved blades and
    gold-tipped stamens."""
    rng = np.random.default_rng(seed)
    core, petal, rim, tip = LILY_PALETTES[family]
    surf = pygame.Surface((size, size), pygame.SRCALPHA)
    c = size * 0.5
    max_r = size * 0.46

    if size < 58:
        n = int(rng.integers(5, 8))
        a0 = float(rng.uniform(0, math.tau))
        pts = []
        for i in range(n * 2):
            a = a0 + i * math.pi / n
            r = max_r * (1.0 if i % 2 == 0 else 0.54) * float(rng.uniform(0.82, 1.12))
            pts.append((c + math.cos(a) * r, c + math.sin(a) * r))
        shade = float(rng.uniform(0.80, 1.15))
        col = (int(clamp(petal[0] * shade, 0, 255)),
               int(clamp(petal[1] * shade, 0, 255)),
               int(clamp(petal[2] * shade, 0, 255)), 240)
        if len(pts) >= 3:
            pygame.draw.polygon(surf, col, pts)
        pygame.draw.circle(surf, (core[0], core[1], core[2], 215), (int(c), int(c)), max(1, int(max_r * 0.34)))
        for _ in range(int(rng.integers(3, 6))):
            a = float(rng.uniform(0, math.tau))
            r = max_r * float(rng.uniform(0.35, 0.85))
            pygame.draw.circle(surf, (tip[0], tip[1], tip[2], 235),
                               (int(c + math.cos(a) * r), int(c + math.sin(a) * r)), max(1, size // 22))
        return surf

    # solid body: keeps the mass continuous where blossoms overlap
    pygame.draw.circle(surf, (core[0], core[1], core[2], 140), (int(c), int(c)), max(1, int(max_r * 0.60)))
    pygame.draw.circle(surf, (petal[0], petal[1], petal[2], 160), (int(c), int(c)), max(1, int(max_r * 0.44)))

    # petals: tapered curved blades
    n_petals = int(rng.integers(6, 9))
    base = float(rng.uniform(0, math.tau))
    for i in range(n_petals):
        ang = base + (i / n_petals) * math.tau + float(rng.uniform(-0.16, 0.16))
        curl = float(rng.uniform(-0.62, 0.62))
        length = max_r * float(rng.uniform(0.72, 0.98))
        w0 = max_r * float(rng.uniform(0.135, 0.195))
        steps = 9
        left, right = [], []
        for k in range(steps + 1):
            u = k / steps
            a_ = ang + curl * (u ** 1.5)
            r = length * (u ** 0.92)
            w = w0 * (1.0 - 0.88 * u)
            px, py = c + math.cos(a_) * r, c + math.sin(a_) * r
            nx, ny = -math.sin(a_), math.cos(a_)
            left.append((px + nx * w, py + ny * w))
            right.append((px - nx * w, py - ny * w))
        poly = left + right[::-1]
        shade = float(rng.uniform(0.72, 1.12))
        col = (int(clamp(petal[0] * shade, 0, 255)),
               int(clamp(petal[1] * shade, 0, 255)),
               int(clamp(petal[2] * shade, 0, 255)), 245)
        if len(poly) >= 3:
            pygame.draw.polygon(surf, col, poly)
            rimcol = (rim[0], rim[1], rim[2], 150)
            pygame.draw.lines(surf, rimcol, False, left[2:], 1)
            pygame.draw.lines(surf, rimcol, False, right[2:], 1)

    pygame.draw.circle(surf, (core[0], core[1], core[2], 245), (int(c), int(c)), max(1, int(size * 0.085)))

    n_st = int(rng.integers(6, 10))
    for i in range(n_st):
        ang = base + 0.4 + (i / n_st) * math.tau + float(rng.uniform(-0.3, 0.3))
        L = max_r * float(rng.uniform(0.85, 1.18))
        mid = ang + float(rng.uniform(-0.3, 0.3))
        p0 = (c, c)
        p1 = (c + math.cos(mid) * L * 0.55, c + math.sin(mid) * L * 0.55)
        p2 = (c + math.cos(ang) * L, c + math.sin(ang) * L)
        pygame.draw.lines(surf, (rim[0], rim[1], rim[2], 120), False, [p0, p1, p2], 1)
        pygame.draw.circle(surf, (tip[0], tip[1], tip[2], 235), (int(p2[0]), int(p2[1])), max(1, size // 30))

    return surf


def build_sprite_bank(base_size=160, variants=4):
    bank = {}
    for fam in FAMILIES:
        bank[fam] = [
            create_spider_lily_sprite(base_size, fam, seed=zlib.crc32(f"{fam}-{v}".encode()) % 99991)
            for v in range(variants)
        ]
    return bank


SIZE_LADDER = [int(round(3.0 * (1.135 ** i))) for i in range(46)]
SIZE_LADDER = [v for v in sorted(set(SIZE_LADDER)) if v <= 330]


def ladder_index(px):
    i = bisect.bisect_left(SIZE_LADDER, px)
    return min(i, len(SIZE_LADDER) - 1)


# =============================================================================
# 4. THE HEART: SIGNED DISTANCE FIELD  (smooth union of rooms, aorta, veins)
# =============================================================================
MOUTH_Y = 1.10          # top of the aortic tube = the blue lily's seat
MOUTH_X = 0.02
BORE_R = 0.265          # clear radius of the aortic bore (the camera fits here)
TUBE_R = 0.325


def _ell(P, c, r):
    dx = (P[:, 0] - c[0]) / r[0]
    dy = (P[:, 1] - c[1]) / r[1]
    dz = (P[:, 2] - c[2]) / r[2]
    return (np.sqrt(dx * dx + dy * dy + dz * dz) - 1.0) * min(r)


def _cyl_y(P, cx, cz, r, y0, y1):
    rad = np.sqrt((P[:, 0] - cx) ** 2 + (P[:, 2] - cz) ** 2) - r
    ax = np.maximum(y0 - P[:, 1], P[:, 1] - y1)
    return np.maximum(rad, ax)


def heart_sdf(P):
    """Anatomical heart: two rooms, an apex, two atria, the aorta — minus the
    aortic bore and the hollow chamber inside."""
    left_room = _ell(P, (-0.28, -0.28, 0.00), (0.62, 0.72, 0.54))
    right_room = _ell(P, (0.30, -0.10, 0.02), (0.58, 0.68, 0.50))
    apex = _ell(P, (-0.05, -1.02, 0.00), (0.40, 0.52, 0.38))
    atrium_l = _ell(P, (-0.50, 0.62, 0.01), (0.40, 0.36, 0.38))
    atrium_r = _ell(P, (0.50, 0.54, -0.02), (0.38, 0.34, 0.36))
    aorta = _cyl_y(P, MOUTH_X, 0.0, TUBE_R, 0.26, MOUTH_Y)

    d = smin(left_room, right_room, 0.30)
    d = smin(d, apex, 0.26)
    d = smin(d, atrium_l, 0.10)
    d = smin(d, atrium_r, 0.10)
    d = smin(d, aorta, 0.14)

    bore = _cyl_y(P, MOUTH_X, 0.0, BORE_R, 0.16, MOUTH_Y + 0.12)
    cavity = _ell(P, (0.00, -0.45, 0.00), (0.55, 0.74, 0.50))
    cut = np.maximum(bore, cavity)
    return np.maximum(d, -cut)


def sdf_normal(P, eps=0.012):
    n = np.zeros_like(P)
    for a in range(3):
        off = np.zeros(3, dtype=np.float32)
        off[a] = eps
        n[:, a] = heart_sdf(P + off) - heart_sdf(P - off)
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-9
    return n


def sample_surface(sdf, lo, hi, cell, min_dist, max_points, seed):
    """Voxel-scan the zero level set, jitter, then Poisson-thin it."""
    rng = np.random.default_rng(seed)
    xs = np.arange(lo[0], hi[0], cell, dtype=np.float32)
    ys = np.arange(lo[1], hi[1], cell, dtype=np.float32)
    zs = np.arange(lo[2], hi[2], cell, dtype=np.float32)
    ZZ, YY = np.meshgrid(zs, ys, indexing="ij")
    yy = YY.ravel()
    zz = ZZ.ravel()
    chunks = []
    for x in xs:
        P = np.empty((yy.size, 3), dtype=np.float32)
        P[:, 0] = x
        P[:, 1] = yy
        P[:, 2] = zz
        d = sdf(P)
        m = np.abs(d) < cell * 0.8
        if m.any():
            chunks.append(P[m])
    if not chunks:
        return np.zeros((0, 3), dtype=np.float32)
    cand = np.concatenate(chunks)
    cand += rng.uniform(-cell * 0.5, cell * 0.5, cand.shape).astype(np.float32)

    inv = 1.0 / min_dist
    grid = {}
    keep = []
    md2 = min_dist * min_dist
    for i in rng.permutation(len(cand)):
        px, py, pz = float(cand[i, 0]), float(cand[i, 1]), float(cand[i, 2])
        kx, ky, kz = int(math.floor(px * inv)), int(math.floor(py * inv)), int(math.floor(pz * inv))
        ok = True
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    cell_pts = grid.get((kx + dx, ky + dy, kz + dz))
                    if not cell_pts:
                        continue
                    for q in cell_pts:
                        if (q[0] - px) ** 2 + (q[1] - py) ** 2 + (q[2] - pz) ** 2 < md2:
                            ok = False
                            break
                    if not ok:
                        break
                if not ok:
                    break
            if not ok:
                break
        if ok:
            keep.append((px, py, pz))
            grid.setdefault((kx, ky, kz), []).append((px, py, pz))
            if len(keep) >= max_points:
                break
    return np.asarray(keep, dtype=np.float32)


def _n3(p, f, ph=0.0):
    return (math.sin(f * 1.7 * p[0] + 1.3 + ph)
            * math.sin(f * 1.3 * p[1] - 0.7 + ph)
            * math.sin(f * 1.9 * p[2] + 2.1 + ph))


def family_for(p, rng):
    """Where the colour families live: crimson body with coherent patches,
    a violet mass over the right atrium, pearl accents at the top corners,
    a gold band across the middle."""
    x, y, z = float(p[0]), float(p[1]), float(p[2])
    n = _n3(p, 2.4) + 0.55 * _n3(p, 5.3, 1.1)
    edge = 0.10 * n

    if y > 0.26 + edge and x > 0.00 + edge and rng.random() < 0.88:
        return "violet" if rng.random() < 0.74 else "plum"
    if y > 0.30 + edge and x < -0.34 + edge and rng.random() < 0.62:
        return "plum"
    if y > 0.46 + edge and abs(x) > 0.34 and rng.random() < 0.34:
        return "pearl"
    if -0.34 + edge < y < 0.14 + edge and x < 0.14 and rng.random() < 0.44:
        return "gold"
    if n < -0.22:
        return "red_dark"
    if n > 0.34:
        return "red_vivid"
    return "red_deep"


def build_heart(n_shell=1700, n_inner=420, n_tube=210, seed=42):
    rng = np.random.default_rng(seed)
    lo = (-1.15, -1.60, -0.95)
    hi = (1.15, 1.36, 0.95)

    # --- outer skin -------------------------------------------------------
    shell = sample_surface(heart_sdf, lo, hi, 0.018, 0.074, n_shell, seed)
    shell_n = sdf_normal(shell)
    # push them a hair off the surface so petals sit on it, not in it
    shell = shell + shell_n * 0.012

    ao = np.clip(0.62 + heart_sdf(shell + shell_n * 0.11) / 0.11 * 0.45, 0.22, 1.0).astype(np.float32)
    fam = [FAM_INDEX[family_for(p, rng)] for p in shell]
    var = rng.integers(0, 4, size=len(shell))
    scl = rng.uniform(0.85, 1.30, size=len(shell)).astype(np.float32)

    # --- inner chamber wall (flowers face inward) -------------------------
    inner = sample_surface(heart_sdf, lo, hi, 0.022, 0.070, n_inner, seed + 7)
    keep = []
    for p in inner:
        n = sdf_normal(p[None, :])[0]
        to_c = np.array([0.0, -0.45, 0.0], dtype=np.float32) - p
        if float(np.dot(n, to_c)) < 0.0:      # only the chamber's own wall
            keep.append((p, n))
    inner_pts = np.asarray([k[0] for k in keep], dtype=np.float32)
    inner_n = -np.asarray([k[1] for k in keep], dtype=np.float32)
    inner = inner_pts - inner_n * 0.012
    inner_fam = [FAM_INDEX[family_for(p, rng)] for p in inner]
    inner_var = rng.integers(0, 4, size=len(inner))
    inner_scl = rng.uniform(0.8, 1.15, size=len(inner)).astype(np.float32)

    # --- aortic bore wall -------------------------------------------------
    ang = rng.uniform(0, math.tau, n_tube).astype(np.float32)
    ty = rng.uniform(0.16, MOUTH_Y, n_tube).astype(np.float32)
    rr = BORE_R - 0.012
    tube_pts = np.stack(
        [MOUTH_X + np.cos(ang) * rr, ty, np.sin(ang) * rr], axis=1
    ).astype(np.float32)
    tube_n = np.stack([-np.cos(ang), np.zeros_like(ang), -np.sin(ang)], axis=1).astype(np.float32)
    tube_fam = [FAM_INDEX["red_vivid" if rng.random() < 0.55 else "red_deep"] for _ in range(n_tube)]
    tube_var = rng.integers(0, 4, size=n_tube)
    tube_scl = rng.uniform(0.55, 0.85, size=n_tube).astype(np.float32)

    return {
        "shell": shell, "shell_n": shell_n, "shell_fam": np.array(fam),
        "shell_var": var, "shell_scl": scl, "shell_ao": ao,
        "inner": inner, "inner_n": inner_n, "inner_fam": np.array(inner_fam),
        "inner_var": inner_var, "inner_scl": inner_scl,
        "tube": tube_pts, "tube_n": tube_n, "tube_fam": np.array(tube_fam),
        "tube_var": tube_var, "tube_scl": tube_scl,
    }


def build_veins(n_veins=9, seed=11):
    """Bright filaments running down the outside of the heart, on the surface."""
    rng = np.random.default_rng(seed)
    veins = []
    for _ in range(n_veins):
        x0 = float(rng.uniform(-0.62, 0.62))
        y0 = float(rng.uniform(0.15, 0.70))
        y1 = float(rng.uniform(-1.30, -0.55))
        sway = float(rng.uniform(0.10, 0.34)) * (1 if rng.random() < 0.5 else -1)
        steps = 14
        pts = []
        for s in range(steps + 1):
            u = s / steps
            y = lerp(y0, y1, u)
            x = x0 + sway * math.sin(u * math.pi * 1.4) + 0.10 * (u ** 2)
            # find the front of the surface at this (x, y)
            zlo, zhi = -0.2, 1.2
            for _ in range(22):
                zm = 0.5 * (zlo + zhi)
                d = float(heart_sdf(np.array([[x, y, zm]], dtype=np.float32))[0])
                if d > 0:
                    zhi = zm
                else:
                    zlo = zm
            z = 0.5 * (zlo + zhi) + 0.015
            pts.append((x, y, z))
        warm = rng.random() < 0.72
        veins.append({
            "pts": np.asarray(pts, dtype=np.float32),
            "col": (236, 62, 48) if warm else (96, 120, 230),
            "w": float(rng.uniform(0.005, 0.011)),
        })
    return veins


def build_blue_crown(seed=7):
    """The electric-blue spider lily seated on the aortic opening: a rosette of
    luminous blades rising out of the mouth, plus tall filaments with gold anthers."""
    rng = np.random.default_rng(seed)
    base = np.array([MOUTH_X, MOUTH_Y - 0.02, 0.0], dtype=np.float32)

    petals = []
    rings = [
        (28, 0.44, 0.42),   # inner: leans out from the mouth
        (34, 0.62, 0.24),   # middle
        (24, 0.82, 0.06),   # outer: splayed wide and low
    ]
    for ring, (n, r_end, h_end) in enumerate(rings):
        for i in range(n):
            a = (i / n) * math.tau + ring * 0.13 + float(rng.uniform(-0.05, 0.05))
            re = r_end * float(rng.uniform(0.82, 1.16))
            he = h_end * float(rng.uniform(0.78, 1.22))
            r0 = float(rng.uniform(0.26, 0.33))
            bow = float(rng.uniform(-0.10, 0.16))
            twist = float(rng.uniform(-0.20, 0.20))
            pts = []
            for k in range(8):
                u = k / 7.0
                aa = a + twist * (u ** 1.7)
                r = r0 + (re - r0) * (u ** 0.85) + bow * math.sin(u * math.pi)
                h = he * (u ** 0.90)
                pts.append([base[0] + math.cos(aa) * r, base[1] + h, base[2] + math.sin(aa) * r])
            petals.append((np.asarray(pts, dtype=np.float32), float(rng.uniform(0.72, 1.0))))

    stamens = []
    for i in range(88):
        a = (i / 88) * math.tau + float(rng.uniform(-0.09, 0.09))
        r0 = float(rng.uniform(0.26, 0.38))
        r1 = float(rng.uniform(0.34, 0.78))
        h = float(rng.uniform(0.38, 0.86))
        sway = float(rng.uniform(-0.16, 0.16))
        pts = []
        for k in range(10):
            u = k / 9.0
            aa = a + sway * (u ** 2)
            r = lerp(r0, r1, u ** 1.05)
            hh = h * (u ** 0.82)
            pts.append([base[0] + math.cos(aa) * r, base[1] + hh, base[2] + math.sin(aa) * r])
        stamens.append(np.asarray(pts, dtype=np.float32))
    petal_arr = np.stack([p[0] for p in petals])
    petal_bright = np.asarray([p[1] for p in petals], dtype=np.float32)
    stamen_arr = np.stack(stamens)
    return base, petal_arr, petal_bright, stamen_arr


# =============================================================================
# 5. SYNTAX-HIGHLIGHTED SCROLLING CODE RENDERER
# =============================================================================
KEYWORDS = {
    "def", "return", "for", "in", "while", "if", "else", "elif",
    "lambda", "True", "False", "None", "and", "or", "not",
}
CONSTANTS = {"RED", "BLUE", "VIOLET"}

TOKEN_RE = re.compile(
    r"(#.*$)|"                       # Comment
    r"(\b\d+(?:\.\d+)?\b)|"          # Number
    r"([A-Za-z_][A-Za-z0-9_]*)|"     # Identifier
    r"([().,:=@+\-*/]+)|"            # Operators/punct
    r"(\s+)"                         # Whitespace
)


class CodeOverlayRenderer:
    """
    Pre-renders the poetic Python script with line numbers and subtle
    cinema-grade syntax highlighting, then scrolls it seamlessly across
    the lower 30% of the screen with smooth top/bottom fade masks.
    """

    def __init__(self, width, height, code_lines):
        self.width = width
        self.height = height
        self.panel_h = int(height * 0.30)
        self.panel_y = height - self.panel_h

        font_size = max(11, int(width * 0.023))
        self.line_h = int(font_size * 1.52)
        self.font = self._load_mono_font(font_size)

        total_h = max(1, len(code_lines) * self.line_h)
        self.total_h = total_h
        self.code_surf = pygame.Surface((width, total_h), pygame.SRCALPHA)

        margin_x = int(width * 0.055)
        num_gap = int(width * 0.068)

        for idx, line in enumerate(code_lines):
            y = idx * self.line_h
            num_txt = self.font.render(f"{idx + 1:>2}", True, (76, 80, 92))
            self.code_surf.blit(num_txt, (margin_x, y))

            x = margin_x + num_gap
            stripped = line.lstrip()
            is_poetic_comment = (
                stripped.startswith("# I ")
                or stripped.startswith("# It ")
                or stripped.startswith("# And ")
                or stripped.startswith("# every ")
            )

            for m in TOKEN_RE.finditer(line):
                tok = m.group(0)
                if m.group(1):
                    col = (232, 232, 240) if is_poetic_comment else (112, 118, 134)
                elif m.group(2):
                    col = (212, 168, 118)
                elif m.group(3):
                    if tok in KEYWORDS:
                        col = (196, 130, 180)
                    elif tok in CONSTANTS:
                        col = (118, 182, 248) if tok == "BLUE" else (238, 112, 132)
                    else:
                        nxt_idx = m.end()
                        if nxt_idx < len(line) and line[nxt_idx] == "(":
                            col = (224, 212, 172)
                        else:
                            col = (198, 204, 218)
                elif m.group(4):
                    col = (146, 152, 168)
                else:
                    col = (198, 204, 218)

                if tok.strip():
                    surf = self.font.render(tok, True, col)
                    self.code_surf.blit(surf, (x, y))
                    x += surf.get_width()
                else:
                    x += self.font.size(tok)[0]

        # Dark backdrop fading upward into the 3D scene
        self.backdrop = pygame.Surface((width, self.panel_h + int(height * 0.08)), pygame.SRCALPHA)
        bh = self.backdrop.get_height()
        fade_band = int(height * 0.11)
        for y in range(bh):
            a = int(255 * smoothstep(0.0, 1.0, y / fade_band)) if y < fade_band else 255
            pygame.draw.line(self.backdrop, (4, 3, 7, a), (0, y), (width, y))

        # Top & bottom fade masks over scrolling code
        self.top_fade = pygame.Surface((width, int(self.panel_h * 0.24)), pygame.SRCALPHA)
        tf_h = self.top_fade.get_height()
        for y in range(tf_h):
            a = int(255 * (1.0 - smoothstep(0.0, 1.0, y / tf_h)))
            pygame.draw.line(self.top_fade, (4, 3, 7, a), (0, y), (width, y))

        self.bot_fade = pygame.Surface((width, int(self.panel_h * 0.22)), pygame.SRCALPHA)
        bf_h = self.bot_fade.get_height()
        for y in range(bf_h):
            a = int(255 * smoothstep(0.0, 1.0, y / bf_h))
            pygame.draw.line(self.bot_fade, (4, 3, 7, a), (0, y), (width, y))

    @staticmethod
    def _load_mono_font(size):
        for name in ("JetBrains Mono", "Fira Code", "Cascadia Mono", "Consolas", "DejaVu Sans Mono", "Courier New"):
            path = pygame.font.match_font(name)
            if path:
                return pygame.font.Font(path, size)
        return pygame.font.SysFont("monospace", size)

    def draw(self, screen, loop_phase):
        screen.blit(self.backdrop, (0, self.height - self.backdrop.get_height()))

        scroll_y = int((loop_phase * self.total_h) % self.total_h)
        clip_rect = pygame.Rect(0, self.panel_y, self.width, self.panel_h)
        prev_clip = screen.get_clip()
        screen.set_clip(clip_rect)

        y1 = self.panel_y - scroll_y
        screen.blit(self.code_surf, (0, y1))
        screen.blit(self.code_surf, (0, y1 + self.total_h))

        screen.blit(self.top_fade, (0, self.panel_y))
        screen.blit(self.bot_fade, (0, self.height - self.bot_fade.get_height()))
        screen.set_clip(prev_clip)


# =============================================================================
# 6. CAMERA PATH
# =============================================================================
def catmull(points, u):
    """Catmull-Rom through `points` (list of 3-vectors), u in [0,1]."""
    n = len(points) - 1
    x = clamp(u, 0.0, 1.0) * n
    i = min(int(x), n - 1)
    t = x - i
    p0 = points[max(i - 1, 0)]
    p1 = points[i]
    p2 = points[i + 1]
    p3 = points[min(i + 2, n)]
    t2, t3 = t * t, t * t * t
    return 0.5 * (
        (2 * p1)
        + (-p0 + p2) * t
        + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2
        + (-p0 + 3 * p1 - 3 * p2 + p3) * t3
    )


def wide_camera(p):
    """The establishing shot; periodic in p so the loop closes cleanly."""
    a = math.tau * p
    pos = np.array([0.12 * math.sin(a), 0.62 + 0.05 * math.sin(2 * a), 5.30 + 0.26 * math.cos(a)],
                   dtype=np.float32)
    tgt = np.array([0.0, 0.03, 0.0], dtype=np.float32)
    return pos, tgt


DIVE_KEYS_POS = [
    (0.160, None),   # filled below with wide_camera(0.16)
    (0.225, (0.100, 1.28, 3.20)),
    (0.280, (0.060, 2.05, 1.35)),
    (0.325, (0.030, 2.22, 0.42)),
    (0.370, (0.020, 2.05, 0.060)),
    (0.420, (0.020, 1.62, 0.020)),
    (0.480, (0.020, 0.82, 0.020)),
    (0.540, (0.010, 0.12, 0.025)),
    (0.600, (0.000, -0.34, 0.060)),
    (0.680, (0.000, -0.62, 0.220)),
    (0.760, (0.000, -0.88, 0.320)),
    (0.850, (0.000, -1.12, 0.200)),
    (0.920, (0.000, -1.18, 0.100)),
]

DIVE_KEYS_TGT = [
    (0.160, None),
    (0.225, (0.00, 0.86, 0.00)),
    (0.280, (0.00, 0.80, 0.00)),
    (0.325, (0.00, 0.40, 0.00)),
    (0.370, (0.00, -0.40, 0.00)),
    (0.420, (0.00, -1.00, 0.00)),
    (0.480, (0.00, -1.30, 0.00)),
    (0.540, (0.00, -1.40, 0.00)),
    (0.600, (0.00, -1.40, 0.00)),
    (0.680, (0.00, -1.34, 0.00)),
    (0.760, (0.00, -1.30, 0.00)),
    (0.850, (0.00, -1.29, 0.00)),
    (0.920, (0.00, -1.29, 0.00)),
]

PH_DIVE_IN = 0.16
PH_DIVE_OUT = 0.94
PH_FADE0 = 0.815
PH_FADE1 = 0.915

_w0 = wide_camera(PH_DIVE_IN)
DIVE_KEYS_POS[0] = (0.160, tuple(float(v) for v in _w0[0]))
DIVE_KEYS_TGT[0] = (0.160, tuple(float(v) for v in _w0[1]))


def dive_camera(p):
    u = (p - PH_DIVE_IN) / (PH_DIVE_OUT - PH_DIVE_IN)
    pos = catmull([np.array(k[1], dtype=np.float32) for k in DIVE_KEYS_POS], u)
    tgt = catmull([np.array(k[1], dtype=np.float32) for k in DIVE_KEYS_TGT], u)
    return pos, tgt


def camera_at(p):
    if p < PH_DIVE_IN:
        return wide_camera(p), False
    if p >= PH_DIVE_OUT:
        return wide_camera(p), False
    return dive_camera(p), True


# =============================================================================
# 7. POST-PROCESSING HELPERS
# =============================================================================
def box_blur(a, r):
    """Separable box blur on a float32 (w,h,3) array."""
    if r < 1:
        return a
    k = 2 * r + 1
    p = np.pad(a, ((r + 1, r), (0, 0), (0, 0)), mode="edge")
    c = np.cumsum(p, axis=0, dtype=np.float32)
    a = (c[k:] - c[:-k]) / k
    p = np.pad(a, ((0, 0), (r + 1, r), (0, 0)), mode="edge")
    c = np.cumsum(p, axis=1, dtype=np.float32)
    a = (c[:, k:] - c[:, :-k]) / k
    return a


def radial_surface(size, rgb, a_max, power=2.0):
    """A soft radial glow, RGBA, `size` x `size`."""
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    half = size * 0.5
    r = np.sqrt((xx - half) ** 2 + (yy - half) ** 2) / half
    a = (np.clip(1.0 - r, 0.0, 1.0) ** power * a_max) / 255.0
    surf = pygame.Surface((size, size))
    arr = np.zeros((size, size, 3), dtype=np.uint8)
    for c in range(3):
        arr[:, :, c] = np.clip(rgb[c] * a, 0, 255).astype(np.uint8)
    pygame.surfarray.blit_array(surf, arr)
    return surf


# =============================================================================
# 8. MAIN 3D SCENE ENGINE
# =============================================================================
NEXT_SCALE = 0.34
NEXT_MOUTH_Y = -1.30
NEXT_OFFSET = np.array([0.0, NEXT_MOUTH_Y - NEXT_SCALE * MOUTH_Y, 0.0], dtype=np.float32)

HERO_SPOTS = [
    ((0.40, -0.86, 0.34), 2.6, "red_vivid"),
    ((-0.44, -0.72, 0.30), 2.2, "red_vivid"),
    ((0.16, -1.02, 0.42), 3.0, "red_deep"),
    ((-0.20, -0.96, 0.46), 2.4, "red_deep"),
    ((0.50, -1.08, 0.12), 2.0, "red_vivid"),
    ((-0.30, -1.18, 0.30), 1.8, "red_dark"),
]


class FloralHeartScene:
    def __init__(self, width=540, height=960, loop_duration=12.0, render_scale=1.0):
        self.out_w = width
        self.out_h = height
        # the 3D scene is drawn at `render_scale` of the output size and
        # upscaled once; bloom, grain and the code overlay stay full size.
        self.width = max(2, int(width * render_scale))
        self.height = max(2, int(height * render_scale))
        self.render_scale = render_scale
        self.loop_duration = loop_duration

        self.cx = self.width * 0.5
        self.cy = self.height * 0.40
        self.fov = self.height * 0.95

        self.sprites = build_sprite_bank()
        self.heart = build_heart()
        self.veins = build_veins()
        self.crown_base, self.crown_petals, self.crown_bright, self.crown_stamens = build_blue_crown()

        # ---- the next heart, waiting inside ------------------------------
        h = self.heart
        self.next_groups = [
            (h["shell"][::4] * NEXT_SCALE + NEXT_OFFSET, h["shell_fam"][::4],
             h["shell_var"][::4], h["shell_scl"][::4], 0.200, "flower"),
            (h["inner"][::5] * NEXT_SCALE + NEXT_OFFSET, h["inner_fam"][::5],
             h["inner_var"][::5], h["inner_scl"][::5], 0.180, "flower"),
        ]
        self.next_crown_base = self.crown_base * NEXT_SCALE + NEXT_OFFSET

        # ---- hero lilies inside the chamber ------------------------------
        rng = np.random.default_rng(5)
        hero_pts, hero_fam, hero_var, hero_scl = [], [], [], []
        for (p, s, fam) in HERO_SPOTS:
            hero_pts.append(p)
            hero_fam.append(FAM_INDEX[fam])
            hero_var.append(int(rng.integers(0, 4)))
            hero_scl.append(s)
        self.hero = (np.asarray(hero_pts, dtype=np.float32), np.asarray(hero_fam),
                     np.asarray(hero_var), np.asarray(hero_scl, dtype=np.float32))

        rngj = np.random.default_rng(77)
        self.shell_jitter = rngj.uniform(0.80, 1.12, size=len(h["shell"])).astype(np.float32)
        self.inner_jitter = rngj.uniform(0.7, 1.05, size=len(h["inner"])).astype(np.float32)
        self._cache = {}
        self._build_post()
        self.code_overlay = CodeOverlayRenderer(self.out_w, self.out_h, POETIC_CODE)
        self.scene_surf = pygame.Surface((self.width, self.height))
        self.up_surf = None if render_scale == 1.0 else pygame.Surface((self.out_w, self.out_h))

    # ---------------------------------------------------------------- post
    def _build_post(self):
        W, H = self.out_w, self.out_h
        # background: near-black with a violet haze behind the heart
        bg = np.zeros((W, H, 3), dtype=np.uint8)
        cx, cy = W * 0.5, H * 0.40
        yy, xx = np.mgrid[0:W, 0:H].astype(np.float32)
        d = np.sqrt(((xx - cx) / (W * 0.95)) ** 2 + ((yy - cy) / (H * 0.75)) ** 2)
        g = np.clip(1.0 - d, 0.0, 1.0) ** 2.2
        bg[:, :, 0] = np.clip(4 + 46 * g, 0, 255).astype(np.uint8)
        bg[:, :, 1] = np.clip(3 + 8 * g, 0, 255).astype(np.uint8)
        bg[:, :, 2] = np.clip(7 + 34 * g, 0, 255).astype(np.uint8)
        self.bg = pygame.surfarray.make_surface(bg)

        # grain
        rng = np.random.default_rng(3)
        self.grain = []
        for _ in range(4):
            n = rng.integers(0, 13, size=(W, H, 3), dtype=np.uint8)
            self.grain.append(pygame.surfarray.make_surface(n))

        # vignette
        r = np.sqrt(((xx - W * 0.5) / (W * 0.62)) ** 2 + ((yy - H * 0.44) / (H * 0.68)) ** 2)
        a = np.clip((r - 0.55) / 0.75, 0, 1) ** 1.5 * 205
        v = pygame.Surface((W, H), pygame.SRCALPHA)
        v.fill((0, 0, 0, 255))
        pygame.surfarray.pixels_alpha(v)[:] = a.astype(np.uint8)
        self.vignette = v

        self.bloom_small = (max(2, W // 5), max(2, H // 5))
        self.glow_blue = radial_surface(192, (46, 128, 255), 235, power=2.3)

    # ------------------------------------------------------------- helpers
    def _frame(self, pos, tgt):
        f = (tgt - pos).astype(np.float32)
        f /= np.linalg.norm(f) + 1e-9
        up = np.array([0.0, 1.0, 0.0], dtype=np.float32)
        r = np.cross(f, up)
        if np.linalg.norm(r) < 1e-4:
            r = np.cross(f, np.array([0.0, 0.0, -1.0], dtype=np.float32))
        r /= np.linalg.norm(r) + 1e-9
        u = np.cross(r, f)
        return np.stack([r, u, f])

    def _sprite(self, fam, var, px):
        li = ladder_index(px)
        key = (fam, var, li)
        s = self._cache.get(key)
        if s is not None:
            return s
        size = SIZE_LADDER[li]
        if size < 20:
            base = self.sprites[FAMILIES[fam]][int(var)]
            s = pygame.transform.smoothscale(base, (size, size))
            self._cache[key] = s
        else:
            s = create_spider_lily_sprite(size, FAMILIES[fam], seed=zlib.crc32(f"{fam}-{var}".encode()) % 99991)
            if len(self._cache) < 420:
                self._cache[key] = s
        return s

    def _blit(self, target, sprite, x, y, alpha):
        if alpha <= 4:
            return
        ps = sprite.get_width()
        if x + ps < 0 or x - ps > self.width or y + ps < 0 or y - ps > self.height:
            return
        sprite.set_alpha(alpha)
        target.blit(sprite, (int(x - ps * 0.5), int(y - ps * 0.5)))

    # -------------------------------------------------------------- drawing
    def _collect(self, items, groups, pts, pos, R, fam, var, scl, size, lit=None, amul=1.0):
        rel = (pts - pos) @ R.T
        z = rel[:, 2]
        zc = np.maximum(z, 0.06)
        sx = self.cx + rel[:, 0] * self.fov / zc
        sy = self.cy - rel[:, 1] * self.fov / zc
        m = (z > 0.13) & (sx > -420) & (sx < self.width + 420) & (sy > -420) & (sy < self.height + 420)
        idx = np.nonzero(m)[0]
        if idx.size == 0:
            return
        gi = len(groups)
        groups.append({
            "sx": sx[idx], "sy": sy[idx], "z": z[idx],
            "fam": fam[idx], "var": var[idx], "scl": scl[idx],
            "size": size, "lit": (lit[idx] if lit is not None else None), "amul": amul,
        })
        items.extend(zip(z[idx].tolist(), [gi] * idx.size, np.arange(idx.size)))

    def draw_pass(self, target, pos, tgt, alpha, p, show_next):
        R = self._frame(pos, tgt)
        W, H, fov = self.width, self.height, self.fov
        beat = heartbeat_signal(self._t, 58.0)
        yaw = 0.09 * math.sin(math.tau * p)
        Ry = rot_y(yaw) @ rot_z(0.13)
        C = np.array([0.0, -0.10, 0.0], dtype=np.float32)
        s = 1.0 + 0.030 * beat

        h = self.heart
        light = np.array([-0.52, 0.52, 0.68], dtype=np.float32)
        light /= np.linalg.norm(light)

        groups = []
        items = []

        shell_amul = 1.0 - smoothstep(0.415, 0.465, p)
        if shell_amul > 0.02:
            pts_w = ((h["shell"] - C) @ Ry.T) * s + C
            n_w = h["shell_n"] @ Ry.T
            diff = (np.clip(n_w @ light, 0.0, 1.0) ** 1.55 * 1.25 + 0.06) * self.shell_jitter * h["shell_ao"]
            self._collect(items, groups, pts_w, pos, R, h["shell_fam"], h["shell_var"],
                          h["shell_scl"], 0.200, lit=diff, amul=shell_amul)

        pts_in = ((h["inner"] - C) @ Ry.T) * s + C
        amb = 0.62 * self.inner_jitter
        self._collect(items, groups, pts_in, pos, R, h["inner_fam"], h["inner_var"],
                      h["inner_scl"], 0.180, lit=amb)

        if 0.30 < p < 0.78:
            pts_tb = ((h["tube"] - C) @ Ry.T) * s + C
            amb2 = np.full(len(pts_tb), 0.72, dtype=np.float32)
            self._collect(items, groups, pts_tb, pos, R, h["tube_fam"], h["tube_var"],
                          h["tube_scl"], 0.110, lit=amb2)

        hp, hf, hv, hs = self.hero
        self._collect(items, groups, hp, pos, R, hf, hv, hs, 0.200,
                      lit=np.full(len(hp), 1.0, dtype=np.float32))

        if show_next:
            for (npts, nfam, nvar, nscl, nsize, _k) in self.next_groups:
                self._collect(items, groups, npts, pos, R, nfam, nvar, nscl, nsize,
                              lit=np.full(len(npts), 0.62, dtype=np.float32))

        items.sort(reverse=True)

        for zz, gi, k in items:
            g = groups[gi]
            px = g["size"] * float(g["scl"][k]) * fov / zz
            if px < 3.2:
                continue
            l = 1.0 if g["lit"] is None else float(g["lit"][k])
            fog = clamp(1.62 - zz / 9.0, 0.10, 1.0)
            a = alpha * g["amul"] * fog * l
            if a <= 0.012:
                continue
            fam = int(g["fam"][k])
            var = int(g["var"][k])
            sprite = self._sprite(fam, var, px)
            self._blit(target, sprite, float(g["sx"][k]), float(g["sy"][k]), int(a * 255))

        self._draw_veins(target, pos, R, alpha, p, Ry, s, C)

        glow = 0.90 + 0.42 * beat
        self._draw_crown(target, pos, R, alpha, s, C, Ry, np.zeros(3, np.float32), glow)
        if show_next:
            self._draw_crown(target, pos, R, alpha * 0.92, s * NEXT_SCALE, C, Ry,
                             NEXT_OFFSET, glow * 0.85)

    def _draw_veins(self, target, pos, R, alpha, p, Ry, s, C):
        if alpha <= 0.02:
            return
        for v in self.veins:
            pts = ((v["pts"] - C) @ Ry.T) * s + C
            rel = (pts - pos) @ R.T
            if np.any(rel[:, 2] <= 0.10):
                continue
            z = rel[:, 2]
            sx = self.cx + rel[:, 0] * self.fov / z
            sy = self.cy - rel[:, 1] * self.fov / z
            zc = float(np.mean(z))
            w = max(1, int(clamp(v["w"] * self.fov / zc, 1, 9)))
            a = int(clamp(alpha * 110 * clamp(1.6 - zc / 9.0, 0.15, 1.0), 0, 255))
            if a < 8:
                continue
            pts2 = [(float(a), float(b)) for a, b in zip(sx.tolist(), sy.tolist())]
            pygame.draw.lines(target, (v["col"][0], v["col"][1], v["col"][2], a), False, pts2, w)
            if w >= 3:
                pygame.draw.lines(target, (255, 120, 90, int(a * 0.45)), False, pts2, max(1, w // 3))

    def _draw_crown(self, target, pos, R, alpha, scale, C, Ry, offset, glow):
        W, H = self.width, self.height
        if alpha <= 0.02:
            return
        base = ((self.crown_base - C) @ Ry.T) * scale + C + offset
        rel = (base - pos) @ R.T
        if rel[2] <= 0.10:
            return
        z = float(rel[2])
        bx = self.cx + rel[0] * self.fov / z
        by = self.cy - rel[1] * self.fov / z

        hr = clamp(0.55 * scale * self.fov / z, 24, self.width * 0.72)
        gl = pygame.transform.smoothscale(self.glow_blue, (int(hr), int(hr)))
        ha = alpha * glow * 130 * clamp((170.0 / hr) ** 1.6, 0.06, 1.0)
        gl.set_alpha(int(clamp(ha, 0, 255)))
        target.blit(gl, (int(bx - hr * 0.5), int(by - hr * 0.5)), special_flags=pygame.BLEND_RGB_ADD)

        # soften the whole rosette when the lens is inside it, so the blades
        # never flood the frame as one flat blue field
        cam_d = float(np.linalg.norm(pos - base.mean(axis=0)))
        inside = 0.34 + 0.66 * clamp((cam_d - 0.9) / 1.5, 0.0, 1.0)
        P = ((self.crown_petals - C) @ Ry.T) * scale + C + offset
        relP = (P - pos) @ R.T
        zp = relP[:, :, 2]
        good = np.all(zp > 0.32, axis=1)
        if good.any():
            xp = np.clip(self.cx + relP[good, :, 0] * self.fov / zp[good], -2 * W, 3 * W)
            yp = np.clip(self.cy - relP[good, :, 1] * self.fov / zp[good], -2 * H, 3 * H)
            br = self.crown_bright[good]
            zmin = zp[good].min(axis=1)
            # fade out blades that come very close to the lens, so a near blade
            # never fills the frame as a flat blue plane
            near = np.clip((zmin - 0.55) / 0.95, 0.0, 1.0)
            for i in range(xp.shape[0]):
                xs = xp[i]
                ys = yp[i]
                n = len(xs)
                left = []
                right = []
                for j in range(n):
                    j0 = max(j - 1, 0)
                    j1 = min(j + 1, n - 1)
                    dx = xs[j1] - xs[j0]
                    dy = ys[j1] - ys[j0]
                    ln = math.hypot(dx, dy) + 1e-6
                    u = j / (n - 1.0)
                    wpx = (0.034 * scale * self.fov / float(zmin[i])) * (1.0 - 0.80 * u)
                    nx = -dy / ln * wpx
                    ny = dx / ln * wpx
                    xj = float(xs[j])
                    yj = float(ys[j])
                    left.append((float(xj + nx), float(yj + ny)))
                    right.append((float(xj - nx), float(yj - ny)))
                poly = left + right[::-1]
                b = float(br[i]) * float(near[i]) * inside
                if b < 0.02:
                    continue
                a1 = int(clamp(alpha * 150 * b, 0, 255))
                pygame.draw.polygon(target, (12, 44, 168, int(a1 * 0.95)), poly)
                mid = [((lx + rx) * 0.5, (ly + ry) * 0.5)
                       for (lx, ly), (rx, ry) in zip(left, right[::-1])]
                pygame.draw.lines(target, (58, 132, 236, int(a1 * 0.60)), False, mid, 1)
                pygame.draw.lines(target, (96, 190, 255, int(a1 * 1.25)), False, left, 1)
                pygame.draw.lines(target, (40, 110, 230, int(a1 * 0.85)), False, right, 1)

        S = ((self.crown_stamens - C) @ Ry.T) * scale + C + offset
        relS = (S - pos) @ R.T
        zs = relS[:, :, 2]
        good = np.all(zs > 0.22, axis=1)
        if good.any():
            xs = np.clip(self.cx + relS[good, :, 0] * self.fov / zs[good], -2 * W, 3 * W)
            ys = np.clip(self.cy - relS[good, :, 1] * self.fov / zs[good], -2 * H, 3 * H)
            zgs = zs[good]
            a = int(clamp(alpha * 180, 0, 255))
            for i in range(xs.shape[0]):
                pts2 = [(float(a), float(b)) for a, b in zip(xs[i].tolist(), ys[i].tolist())]
                pygame.draw.lines(target, (86, 168, 255, a), False, pts2, 1)
                tx, ty = pts2[-1]
                zt = float(zgs[i][-1])
                r = int(clamp(0.013 * scale * self.fov / zt, 1, 8))
                pygame.draw.circle(target, (255, 226, 150, a), (int(tx), int(ty)), r)

    # --------------------------------------------------------------- frame
    def _alphas(self, p):
        if p < PH_DIVE_IN:
            return 0.0, 1.0
        if p < PH_FADE0:
            return 1.0, 0.0
        if p >= PH_DIVE_OUT:
            return 0.0, 1.0
        u = smoothstep(PH_FADE0, PH_DIVE_OUT, p)
        return 1.0 - u, u

    def render_frame(self, screen, time_s):
        self._t = time_s
        p = (time_s % self.loop_duration) / self.loop_duration
        a_dive, a_wide = self._alphas(p)

        target = self.scene_surf
        target.blit(self.bg, (0, 0))

        if a_wide > 0.004:
            pos, tgt = wide_camera(p)
            self.draw_pass(target, pos, tgt, a_wide, p, False)

        if a_dive > 0.004:
            pos, tgt = dive_camera(p)
            self.draw_pass(target, pos, tgt, a_dive, p, p > 0.40)

        if self.up_surf is None:
            screen.blit(target, (0, 0))
        else:
            pygame.transform.smoothscale(target, (self.out_w, self.out_h), self.up_surf)
            screen.blit(self.up_surf, (0, 0))

        screen.fill((176, 176, 176), special_flags=pygame.BLEND_RGB_MULT)
        self._post(screen)
        self.code_overlay.draw(screen, p)

    def _post(self, screen):
        W, H = self.out_w, self.out_h
        # bloom
        sw, sh = self.bloom_small
        small = pygame.transform.smoothscale(screen, (sw, sh))
        arr = pygame.surfarray.array3d(small).astype(np.float32)
        arr = np.maximum(arr - 58.0, 0.0) * 0.92
        arr = box_blur(arr, 3)
        arr = box_blur(arr, 8)
        np.clip(arr, 0, 255, out=arr)
        bloom = pygame.transform.smoothscale(pygame.surfarray.make_surface(arr.astype(np.uint8)), (W, H))
        screen.blit(bloom, (0, 0), special_flags=pygame.BLEND_RGB_ADD)

        # grain
        gi = int(self._t * 24) % len(self.grain)
        screen.blit(self.grain[gi], (0, 0), special_flags=pygame.BLEND_RGB_ADD)

        # vignette
        screen.blit(self.vignette, (0, 0))


# =============================================================================
# 9. RUNNER (LIVE PREVIEW + MP4 EXPORT)
# =============================================================================
def run_live(width, height, fps, loop_duration):
    pygame.init()
    screen = pygame.display.set_mode((width, height))
    pygame.display.set_caption("Floral Heart — Procedural Spider Lily Heart")
    clock = pygame.time.Clock()

    scene = FloralHeartScene(width=width, height=height, loop_duration=loop_duration)
    paused = False
    sim_time = 0.0
    shot_count = 0

    running = True
    while running:
        dt = clock.tick(fps) / 1000.0
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
            elif event.type == pygame.KEYDOWN:
                if event.key in (pygame.K_ESCAPE, pygame.K_q):
                    running = False
                elif event.key == pygame.K_SPACE:
                    paused = not paused
                elif event.key == pygame.K_r:
                    sim_time = 0.0
                elif event.key == pygame.K_s:
                    shot_count += 1
                    fname = f"floral_heart_frame_{shot_count:02d}.png"
                    pygame.image.save(screen, fname)
                    print(f"[Saved screenshot] {fname}")

        if not paused:
            sim_time += dt

        scene.render_frame(screen, sim_time)
        pygame.display.flip()

    pygame.quit()


def export_video(width, height, fps, loop_duration, loops, out_path):
    """Renders crisp headless frames directly to MP4 via FFmpeg."""
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    surface = pygame.Surface((width, height))
    render_scale = 1.0 if width >= 900 else 1.0
    scene = FloralHeartScene(width=width, height=height, loop_duration=loop_duration,
                             render_scale=render_scale)

    total_frames = int(fps * loop_duration * loops)
    cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}",
        "-r", str(fps),
        "-i", "-",
        "-an",
        "-vcodec", "libx264",
        "-pix_fmt", "yuv420p",
        "-crf", "17",
        "-preset", "medium",
        out_path,
    ]

    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    except FileNotFoundError:
        print("Error: ffmpeg not found in PATH. Install FFmpeg or run without --export for live preview.")
        pygame.quit()
        sys.exit(1)

    print(f"Rendering {total_frames} frames ({width}x{height} @ {fps}fps) -> {out_path} ...")
    for f in range(total_frames):
        t = f / float(fps)
        scene.render_frame(surface, t)
        raw = pygame.image.tostring(surface, "RGB")
        proc.stdin.write(raw)
        if (f + 1) % max(1, fps) == 0 or f == total_frames - 1:
            pct = (f + 1) * 100.0 / total_frames
            print(f"  Progress: {f + 1}/{total_frames} ({pct:.1f}%)", end="\r", flush=True)

    proc.stdin.close()
    proc.wait()
    pygame.quit()
    print(f"\nDone! Video saved to: {out_path}")


def main():
    parser = argparse.ArgumentParser(description="Procedural 3D Floral Heart Animation")
    parser.add_argument("--export", action="store_true", help="Export directly to MP4 via FFmpeg")
    parser.add_argument("--width", type=int, default=None, help="Output width (default: 540 live / 1080 export)")
    parser.add_argument("--height", type=int, default=None, help="Output height (default: 960 live / 1920 export)")
    parser.add_argument("--fps", type=int, default=60, help="Frames per second (default: 60)")
    parser.add_argument("--duration", type=float, default=12.0, help="Duration of 1 seamless loop in seconds")
    parser.add_argument("--loops", type=int, default=2, help="Number of loops when exporting MP4")
    parser.add_argument("--out", type=str, default="floral_heart.mp4", help="Output MP4 filename")
    args = parser.parse_args()

    if args.export:
        w = args.width or 1080
        h = args.height or 1920
        export_video(w, h, args.fps, args.duration, args.loops, args.out)
    else:
        w = args.width or 540
        h = args.height or 960
        run_live(w, h, args.fps, args.duration)


if __name__ == "__main__":
    main()
