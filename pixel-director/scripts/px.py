#!/usr/bin/env python3
"""pixel-director: one art bible per game. Every sprite is fitted to it and audited against it.

  px.py init    write art/art-bible.json (resolution, heights per class, master palette, outline, motion)
  px.py fit     bring ANY picture (AI pixel art, HD art, an upscaled export) onto the bible:
                real 1x pixels at the planned height, palette locked, binary alpha, one outline colour
  px.py plate   a whole background picture brought down to game pixels on the bible's palette
  px.py ruler   an approved sprite enlarged on a key colour, to show an image model the pixel size to follow
  px.py motion  whole-pixel preset motions from one approved sprite (idle, hop, attack, hurt, die)
  px.py audit   measure every sprite against the bible, draw the line-up sheet, exit 1 on a failed check
  px.py qa      did it come out as intended: style against the anchor, each motion against what its action
                means, one QA sheet per asset and a GIF per motion for a person to watch
  px.py sheet   pack a sprite's frames into a sheet with Aseprite-style JSON

Needs Python 3.10+, numpy and Pillow. Techniques borrowed from MIT projects (see references/research.md):
grid reading by an edge-profile comb (Sprite Fusion Pixel Snapper, Agent Sprite Forge), a mode per cell
instead of an average (codixel, Agent Sprite Forge), a palette lock in OKLab, one line colour for a cast.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

SCHEMA = "pixel-director.bible.v1"

# Public palettes, values checked against lospec.com/palette-list/<slug>.json (2026-12-18).
PALETTES = {
    "sweetie16": ("Sweetie 16, GrafxKid", "1a1c2c 5d275d b13e53 ef7d57 ffcd75 a7f070 38b764 257179 29366f 3b5dc9 41a6f6 73eff7 f4f4f4 94b0c2 566c86 333c57"),
    "pico8": ("PICO-8, Lexaloffle", "000000 1d2b53 7e2553 008751 ab5236 5f574f c2c3c7 fff1e8 ff004d ffa300 ffec27 00e436 29adff 83769c ff77a8 ffccaa"),
    "endesga32": ("Endesga 32, ENDESGA", "be4a2f d77643 ead4aa e4a672 b86f50 733e39 3e2731 a22633 e43b44 f77622 feae34 fee761 63c74d 3e8948 265c42 193c3e 124e89 0099db 2ce8f5 ffffff c0cbdc 8b9bb4 5a6988 3a4466 262b44 181425 ff0044 68386c b55088 f6757a e8b796 c28569"),
    "apollo": ("Apollo, AdamCYounis", "172038 253a5e 3c5e8b 4f8fba 73bed3 a4dddb 19332d 25562e 468232 75a743 a8ca58 d0da91 4d2b32 7a4841 ad7757 c09473 d7b594 e7d5b3 341c27 602c2c 884b2b be772b de9e41 e8c170 241527 411d31 752438 a53030 cf573c da863e 1e1d39 402751 7a367b a23e8c c65197 df84a5 090a14 10141f 151d28 202e37 394a50 577277 819796 a8b5b2 c7cfcc ebede9"),
    "resurrect64": ("Resurrect 64, Kerrie Lake", "2e222f 3e3546 625565 966c6c ab947a 694f62 7f708a 9babb2 c7dcd0 ffffff 6e2727 b33831 ea4f36 f57d4a ae2334 e83b3b fb6b1d f79617 f9c22b 7a3045 9e4539 cd683d e6904e fbb954 4c3e24 676633 a2a947 d5e04b fbff86 165a4c 239063 1ebc73 91db69 cddf6c 313638 374e4a 547e64 92a984 b2ba90 0b5e65 0b8a8f 0eaf9b 30e1b9 8ff8e2 323353 484a77 4d65b4 4d9be6 8fd3ff 45293f 6b3e75 905ea9 a884f3 eaaded 753c54 a24b6f cf657f ed8099 831c5d c32454 f04f78 f68181 fca790 fdcbb0"),
}
GROUNDED = {"idle", "walk", "run", "attack", "hurt"}


def die(msg: str, code: int = 1):
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(code)


# ----------------------------------------------------------------------------- colour

def hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        die(f"색상 값이 잘못됨: {h!r}")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def rgb_hex(c) -> str:
    return "#%02x%02x%02x" % (int(c[0]), int(c[1]), int(c[2]))


def oklab(rgb: np.ndarray) -> np.ndarray:
    c = rgb.astype(np.float64) / 255.0
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    l = 0.4122214708 * c[..., 0] + 0.5363325363 * c[..., 1] + 0.0514459929 * c[..., 2]
    m = 0.2119034982 * c[..., 0] + 0.6806995451 * c[..., 1] + 0.1073969566 * c[..., 2]
    s = 0.0883024619 * c[..., 0] + 0.2817188376 * c[..., 1] + 0.6299787005 * c[..., 2]
    l, m, s = np.cbrt(l), np.cbrt(m), np.cbrt(s)
    return np.stack([0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
                     1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
                     0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s], -1)


def nearest_index(rgb: np.ndarray, pal: np.ndarray) -> np.ndarray:
    """Index of the nearest palette colour (OKLab) for each pixel of an (..., 3) uint8 array."""
    flat = rgb.reshape(-1, 3).astype(np.uint32)
    packed = (flat[:, 0] << 16) | (flat[:, 1] << 8) | flat[:, 2]
    uniq, inv = np.unique(packed, return_inverse=True)
    u = np.stack([(uniq >> 16) & 255, (uniq >> 8) & 255, uniq & 255], -1).astype(np.uint8)
    ul, pl = oklab(u), oklab(pal)
    out = np.empty(len(u), dtype=np.int32)
    for i in range(0, len(u), 20000):
        d = ((ul[i:i + 20000, None, :] - pl[None, :, :]) ** 2).sum(-1)
        out[i:i + 20000] = d.argmin(1)
    return out[inv].reshape(rgb.shape[:-1])


# ----------------------------------------------------------------------------- bible

def load_bible(path: str | None) -> tuple[dict, Path]:
    p = Path(path) if path else Path("art/art-bible.json")
    if not p.exists():
        die(f"아트 바이블이 없음: {p}. 먼저 `px.py init`으로 만든다.")
    b = json.loads(p.read_text(encoding="utf-8"))
    if b.get("schema") != SCHEMA:
        die(f"{p}: schema가 {SCHEMA}가 아님")
    return b, p.parent


def bible_palette(b: dict) -> np.ndarray:
    return np.array([hex_rgb(c) for c in b["palette"]["colors"]], dtype=np.uint8)


def class_rule(b: dict, cls: str) -> dict:
    if cls not in b["sizes"]:
        die(f"바이블에 없는 클래스: {cls} (있는 것: {', '.join(b['sizes'])})")
    return b["sizes"][cls]


def frame_canvas(h: int) -> tuple[int, int, tuple[int, int]]:
    """Shared canvas of a sprite's frames: room for a lunge and a hop; the root is the bottom centre."""
    w = 3 * h                              # a thrust or a lunge reaches a body-height past the feet
    w += w % 2
    ch = h + max(4, h // 2)
    return w, ch, (w // 2, ch - 1)


def cmd_init(a):
    out = Path(a.out)
    bp = out / "art-bible.json"
    if bp.exists() and not a.force:
        die(f"{bp}가 이미 있음. 바이블은 게임당 하나: 고치려면 파일을 직접 수정하거나 --force.")
    if a.palette in PALETTES:
        pname, cols = PALETTES[a.palette]
        colors = ["#" + c for c in cols.split()]
    else:
        pf = Path(a.palette)
        if not pf.exists():
            die(f"팔레트를 찾을 수 없음: {a.palette} (내장: {', '.join(PALETTES)}, 또는 .hex 파일 경로)")
        colors = [rgb_hex(hex_rgb(x)) for x in pf.read_text().split() if x.strip()]
        pname = pf.stem
    if not 4 <= len(colors) <= 256:
        die("팔레트는 4~256색")
    try:
        sw, sh = (int(v) for v in a.screen.lower().split("x"))
    except ValueError:
        die("--screen 은 320x180 같은 형식")
    hero, tile = a.hero, a.tile
    pal = np.array([hex_rgb(c) for c in colors], dtype=np.uint8)
    darkest = colors[int(oklab(pal)[:, 0].argmin())]
    ex = lambda h: {"h": int(h), "rule": "exact"}
    mx = lambda h: {"h": int(h), "rule": "max"}
    bible = {
        "schema": SCHEMA,
        "game": a.game,
        "view": a.view,
        "screen": [sw, sh],
        "display_scale": a.scale,
        "tile": tile,
        "sizes": {
            "hero": ex(hero), "npc": ex(hero), "mob": ex(hero), "mob_small": ex(max(8, round(hero * 0.6))),
            "boss": ex(hero * 2), "animal": mx(hero), "prop": mx(tile * 2), "item": mx(tile), "icon": mx(tile),
        },
        "size_tolerance": max(1, round(hero * 0.04)),
        "palette": {"name": pname, "colors": colors},
        "max_colors_per_sprite": 16 if hero <= 32 else 24,
        "outline": {"mode": a.outline, "color": darkest},
        "light": "top-left",
        "facing": "right",
        "motion": {
            "fps": 10,
            "actions": {
                "idle": {"frames": 4, "loop": True},
                "walk": {"frames": 6, "loop": True},
                "run": {"frames": 6, "loop": True},
                "hop": {"frames": 4, "loop": True},
                "attack": {"frames": 6, "loop": False, "hit_frame": 2},
                "hurt": {"frames": 3, "loop": False},
                "die": {"frames": 6, "loop": False},
            },
        },
        "anchors": [],
        "assets": {},
    }
    (out / "sprites").mkdir(parents=True, exist_ok=True)
    (out / "source").mkdir(exist_ok=True)
    (out / "review").mkdir(exist_ok=True)
    bp.write_text(json.dumps(bible, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"bible": str(bp), "palette": pname, "colors": len(colors), "hero_h": hero,
                      "outline": bible["outline"], "sizes": {k: v["h"] for k, v in bible["sizes"].items()}},
                     ensure_ascii=False))


# ----------------------------------------------------------------------------- reading a picture

def border_connected(cand: np.ndarray) -> np.ndarray:
    """The part of a boolean mask that touches the picture's border."""
    try:
        from scipy import ndimage  # type: ignore
        lab, _ = ndimage.label(cand)
        ids = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
        return np.isin(lab, ids[ids > 0])
    except ImportError:
        h, w = cand.shape
        pad = np.full((h + 2, w + 2), 255, dtype=np.uint8)
        pad[1:-1, 1:-1] = np.where(cand, 255, 0)
        im = Image.fromarray(pad).copy()          # fromarray shares a read-only buffer: a fill needs its own
        ImageDraw.floodfill(im, (0, 0), 128)
        return np.asarray(im)[1:-1, 1:-1] == 128


def subject_mask(rgba: np.ndarray, bg: str, tol: float, strays: bool = True) -> tuple[np.ndarray, dict]:
    """True where the subject is. A real alpha channel wins; otherwise the flat background is keyed out."""
    alpha = rgba[..., 3]
    if bg == "alpha" or (bg == "auto" and (alpha < 250).mean() > 0.01):
        return alpha >= 128, {"background": "alpha"}
    rgb = rgba[..., :3]
    if bg == "auto":
        edge = np.concatenate([rgb[:2].reshape(-1, 3), rgb[-2:].reshape(-1, 3),
                               rgb[:, :2].reshape(-1, 3), rgb[:, -2:].reshape(-1, 3)])
        key = np.median(edge, axis=0).astype(np.uint8)
        spread = float(np.sqrt(((oklab(edge) - oklab(key)) ** 2).sum(-1)).mean())
        if spread > 0.06:
            die("배경이 단색이 아님(가짜 체커보드·그라데이션·장면). 단색 배경으로 다시 생성하거나 "
                "투명 PNG를 쓰고 --bg alpha, 또는 --bg '#rrggbb'로 배경색을 지정한다.")
    else:
        key = np.array(hex_rgb(bg), dtype=np.uint8)
    kl = oklab(key)
    cand = np.sqrt(((oklab(rgb) - kl) ** 2).sum(-1)) < tol
    chroma = float(math.hypot(kl[1], kl[2]))
    # A chroma key (magenta, green) is removed everywhere, holes between limbs included; a white or
    # grey ground only where it touches the border, so a white shirt or an eye is kept.
    gone = cand if chroma > 0.15 else border_connected(cand)
    if chroma > 0.15:                       # the soft edge of a keyed picture is the key mixed into the subject
        near = gone.copy()
        for _ in range(3):
            near = neighbours(near) > 0
        gone |= near & (np.sqrt(((oklab(rgb) - kl) ** 2).sum(-1)) < tol * 2.2)
    mask, dropped = drop_strays(~gone) if strays else (~gone, 0)     # a sheet holds many subjects: keep them all
    return mask, {"background": rgb_hex(key), "key_like": chroma > 0.15, "strays_dropped": dropped}


def drop_strays(mask: np.ndarray) -> tuple[np.ndarray, int]:
    """Remove small things far from the subject: a watermark in a corner, a stray mark. Needs scipy."""
    try:
        from scipy import ndimage  # type: ignore
    except ImportError:
        return mask, 0
    lab, n = ndimage.label(mask, structure=np.ones((3, 3)))
    if n < 2:
        return mask, 0
    area = np.bincount(lab.ravel())[1:]
    main = int(area.argmax())
    boxes = ndimage.find_objects(lab)
    my, mx = boxes[main]
    py, px = mask.shape[0] * 0.04, mask.shape[1] * 0.04
    keep, dropped = np.zeros(n + 1, bool), 0
    for i, (sy, sx) in enumerate(boxes):
        near = sy.start < my.stop + py and sy.stop > my.start - py and sx.start < mx.stop + px and sx.stop > mx.start - px
        keep[i + 1] = i == main or near or area[i] >= 0.02 * area[main]
        dropped += not keep[i + 1]
    return keep[lab], dropped


def edge_profiles(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    a = rgb.astype(np.float32)
    px = np.abs(a[:, 1:] - a[:, :-1]).sum(-1).sum(0)
    py = np.abs(a[1:] - a[:-1]).sum(-1).sum(1)
    return px, py


def comb(profile: np.ndarray, p: float) -> tuple[float, float]:
    """Best mean of the profile on a comb of period p, and its phase."""
    n = len(profile)
    phases = np.arange(0, p, max(0.25, p / 24))
    ks = np.arange(int(n / p) + 2)
    pos = np.rint(phases[:, None] + ks[None, :] * p).astype(int)
    ok = pos < n
    vals = np.where(ok, profile[np.clip(pos, 0, n - 1)], 0.0).sum(1) / np.maximum(ok.sum(1), 1)
    i = int(vals.argmax())
    return float(vals[i]), float(phases[i])


def find_cell(rgb: np.ndarray) -> dict:
    """The size of one art pixel in source pixels, when the picture has a grid at all."""
    px, py = edge_profiles(rgb)
    base = (px.mean() + py.mean()) / 2 + 1e-9
    top = min(64.0, min(rgb.shape[0], rgb.shape[1]) / 12)
    if top < 2.2:
        return {"cell": None, "contrast": 0.0}
    cands, p = [], 2.0
    while p <= top:
        cands.append(p)
        p *= 1.01
    score = np.array([(comb(px, q)[0] + comb(py, q)[0]) / 2 / base for q in cands])
    best = float(score.max())
    if best < 1.8:
        return {"cell": None, "contrast": round(best, 2)}
    first = cands[int(np.argmax(score >= 0.8 * best))]      # the smallest period that is not a multiple
    fine = np.arange(first * 0.93, first * 1.07, 0.01)
    fscore = np.array([(comb(px, q)[0] + comb(py, q)[0]) / 2 / base for q in fine])
    cell = float(fine[int(fscore.argmax())])
    return {"cell": cell, "contrast": round(float(fscore.max()), 2),
            "phase": [comb(px, cell)[1] + 1, comb(py, cell)[1] + 1]}   # +1: a diff sits between two pixels


def read_cells(idx: np.ndarray, K: int, cell_x: float, cell_y: float, ox: float, oy: float) -> tuple[np.ndarray, float]:
    """One palette index per cell: the most common colour of the cell's centre. K means transparent.
    Also the share of the subject's pixels that have their cell's colour: low means detail was lost."""
    h, w = idx.shape
    xs, ys = (np.arange(w) + 0.5 - ox) / cell_x, (np.arange(h) + 0.5 - oy) / cell_y
    cx, cy = np.floor(xs).astype(int), np.floor(ys).astype(int)
    cx -= cx.min()
    cy -= cy.min()
    fx, fy = xs - np.floor(xs), ys - np.floor(ys)
    inx = (fx > 0.2) & (fx < 0.8) if cell_x >= 4 else np.ones(w, bool)
    iny = (fy > 0.2) & (fy < 0.8) if cell_y >= 4 else np.ones(h, bool)
    cols, rows = int(cx.max()) + 1, int(cy.max()) + 1
    cid = (cy[:, None] * cols + cx[None, :])[np.ix_(iny, inx)]
    val = idx[np.ix_(iny, inx)]
    counts = np.bincount((cid * (K + 1) + val).ravel(), minlength=rows * cols * (K + 1)).reshape(rows * cols, K + 1)
    total = counts.sum(1)
    colour = counts[:, :K].argmax(1)
    opaque = counts[:, :K].sum(1) * 2 >= np.maximum(total, 1)
    agree = counts[:, :K].max(1)[opaque].sum() / max(1, counts[:, :K][opaque].sum())
    return np.where(opaque & (total > 0), colour, K).reshape(rows, cols), float(agree)


def trim(s: np.ndarray, K: int) -> np.ndarray:
    op = s != K
    if not op.any():
        die("읽은 결과가 비어 있음: 배경 인식이 틀렸을 수 있다 (--bg, --bg-tol 확인)")
    ys, xs = np.where(op.any(1))[0], np.where(op.any(0))[0]
    return s[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1]


def neighbours(op: np.ndarray, eight: bool = False) -> np.ndarray:
    p = np.pad(op, 1).astype(np.int32)
    n = p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:]
    if eight:
        n = n + p[:-2, :-2] + p[:-2, 2:] + p[2:, :-2] + p[2:, 2:]
    return n


def edge_of(op: np.ndarray) -> np.ndarray:
    """Opaque pixels that touch a transparent one (4 neighbours) or the border."""
    return op & (neighbours(op) < 4)


def tidy(s: np.ndarray, K: int) -> np.ndarray:
    s = s.copy()
    op = s != K
    s[op & (neighbours(op, eight=True) == 0)] = K                 # specks floating free
    op = s != K
    for y, x in zip(*np.where(~op & (neighbours(op) == 4))):      # one-pixel holes
        s[y, x] = s[y, x - 1]
    return s


def apply_outline(s: np.ndarray, K: int, pal: np.ndarray, bible: dict, how: str,
                  planned: int | None = None, tol: int = 1) -> tuple[np.ndarray, str]:
    mode = bible["outline"]["mode"]
    if mode != "solid" or how == "keep":
        return s, "kept"
    if how == "auto" and planned and abs(s.shape[0] - planned) <= tol < abs(s.shape[0] + 2 - planned):
        how = "recolor"                     # a ring would make it too tall: the line goes on the edge instead
    line = int(nearest_index(np.array([hex_rgb(bible["outline"]["color"])], dtype=np.uint8), pal)[0])
    op = s != K
    e = edge_of(op)
    dark = oklab(pal)[:, 0] < 0.45
    share = float(dark[s[e]].mean()) if e.any() else 0.0
    if share >= 0.6 or how == "recolor":
        s = s.copy()
        s[e] = line                                               # one line colour, gaps closed
        return s, "unified" if share >= 0.6 else "drawn_on_edge"
    out = np.full((s.shape[0] + 2, s.shape[1] + 2), K, dtype=s.dtype)
    out[1:-1, 1:-1] = s
    ring = (neighbours(out != K) > 0) & (out == K)
    out[ring] = line
    return out, "added"


def limit_colours(s: np.ndarray, K: int, pal: np.ndarray, most: int) -> np.ndarray:
    """Fold the rarest colours into their nearest neighbour until the sprite uses at most `most`."""
    s = s.copy()
    lab = oklab(pal)
    while True:
        used, count = np.unique(s[s != K], return_counts=True)
        if len(used) <= most:
            return s
        rare = used[int(count.argmin())]
        rest = used[used != rare]
        s[s == rare] = rest[int(((lab[rest] - lab[rare]) ** 2).sum(-1).argmin())]


def to_rgba(s: np.ndarray, K: int, pal: np.ndarray) -> np.ndarray:
    out = np.zeros(s.shape + (4,), dtype=np.uint8)
    op = s != K
    out[op, :3] = pal[s[op]]
    out[op, 3] = 255
    return out


def feet_x(op: np.ndarray) -> int:
    rows = np.where(op.any(1))[0]
    low = op[max(rows[0], rows[-1] - max(1, len(rows) // 7)):rows[-1] + 1]
    xs = np.where(low.any(0))[0]
    return int(round((xs[0] + xs[-1]) / 2))


def head_x(op: np.ndarray) -> float:
    """Centre of the top third of the figure: the head, the part of a walking body that does not swing."""
    rows = np.where(op.any(1))[0]
    top = op[rows[0]:rows[0] + max(2, len(rows) * 3 // 10)]
    return float(np.where(top)[1].mean())


def on_canvas(rgba: np.ndarray, w: int, h: int, root: tuple[int, int], dx: int = 0, dy: int = 0,
              head_at: float | None = None, centre_at: tuple[float, float] | None = None) -> np.ndarray:
    """Paste a tight sprite on a w x h canvas with its feet on the root. Anything outside is an error.
    With head_at the head is put at that x instead: a stride moves the feet apart, never the head."""
    op = rgba[..., 3] > 0
    x0 = (round(head_at - head_x(op)) if head_at is not None else root[0] - feet_x(op)) + dx
    y0 = root[1] - (rgba.shape[0] - 1) + dy
    if centre_at is not None:               # a flyer has no feet: its middle is what stays put
        ys, xs = np.where(op)
        x0, y0 = round(centre_at[0] - xs.mean()) + dx, round(centre_at[1] - ys.mean()) + dy
    if x0 < 0 or y0 < 0 or x0 + rgba.shape[1] > w or y0 + rgba.shape[0] > h:
        die(f"프레임이 캔버스({w}x{h}) 밖으로 나감: 스프라이트 {rgba.shape[1]}x{rgba.shape[0]}")
    out = np.zeros((h, w, 4), dtype=np.uint8)
    out[y0:y0 + rgba.shape[0], x0:x0 + rgba.shape[1]] = rgba
    return out


def save_png(rgba: np.ndarray, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    a = rgba.copy()
    a[a[..., 3] == 0] = 0
    Image.fromarray(a, "RGBA").save(path)


def scaled(rgba: np.ndarray, k: int) -> Image.Image:
    return Image.fromarray(rgba, "RGBA").resize((rgba.shape[1] * k, rgba.shape[0] * k), Image.NEAREST)


def cmd_fit(a):
    bible, root = load_bible(a.bible)
    rule = class_rule(bible, a.cls)
    pal = bible_palette(bible)
    K = len(pal)
    planned = a.height or rule["h"]
    if rule["rule"] == "max" and planned > rule["h"]:
        die(f"--height {planned} 가 클래스 {a.cls}의 최대 {rule['h']} 보다 큼")
    tol = bible.get("size_tolerance", 1)
    src = Path(a.input)
    rgba = np.asarray(Image.open(src).convert("RGBA"))
    mask, info = subject_mask(rgba, a.bg, a.bg_tol)
    if not mask.any():
        die("피사체를 찾지 못함 (전부 배경으로 읽힘)")
    ys, xs = np.where(mask.any(1))[0], np.where(mask.any(0))[0]
    y0, y1, x0, x1 = ys[0], ys[-1] + 1, xs[0], xs[-1] + 1
    crop, cmask = rgba[y0:y1, x0:x1, :3], mask[y0:y1, x0:x1]
    idx = np.where(cmask, nearest_index(crop, pal), K)

    like = json.loads(Path(a.like).read_text()) if a.like else None
    grid = {"cell": None, "contrast": 0.0}
    if like:
        cell, path = float(like["cell"]), "like"
    elif a.cell != "auto":
        cell, path = float(a.cell), "given"
    elif (y1 - y0) <= planned * 1.5:
        cell, path = None, "size"                                  # already about 1x: no grid to look for
    else:
        grid = find_cell(crop)
        cell, path = grid["cell"], "grid"

    def read(c: float, phase=None) -> tuple[np.ndarray, str, float]:
        ox, oy = phase if phase else (0.0, 0.0)
        s, agree = read_cells(idx, K, c, c, ox % c, oy % c)
        s = limit_colours(tidy(trim(s, K), K), K, pal, bible.get("max_colors_per_sprite", 16) - 1)
        s, how = apply_outline(trim(s, K), K, pal, bible, a.outline,
                               planned if rule["rule"] == "exact" else None, tol)
        return s, how, agree

    sprite = how = None
    agree = 1.0
    if cell:
        sprite, how, agree = read(cell, grid.get("phase"))
        rows = sprite.shape[0]
        # a max class has a hard ceiling (the class) and a wish (--height): only the ceiling forces a re-read
        off = abs(rows - planned) > tol if rule["rule"] == "exact" else rows > rule["h"]
        if off and rows < planned and path != "grid":
            off = False                      # drawn smaller than planned on a known lattice: never enlarge, audit decides
        if a.action and path in ("given", "like") and rows <= rule["h"] * 1.6:
            off = False                      # a pose crouches or reaches up: its height is not the character's height
        if off and rows < planned and path == "grid":
            die(f"원본은 {rows}줄짜리 픽셀 아트인데 클래스 {a.cls}는 {planned}줄: 픽셀 아트는 키울 수 없다. "
                f"더 세밀하게 다시 만들거나, {rows}줄에 맞는 클래스·--height 로 계획한다.")
        if off and path != "like" and not a.keep_size:
            info["grid_rows"] = rows
            sprite = None
    if sprite is None:
        path = "size"
        target = planned
        if (y1 - y0) < planned - tol and rule["rule"] == "exact":
            die(f"원본 피사체가 {y1 - y0}px로 계획 {planned}px보다 작음: 픽셀 아트는 키울 수 없다. 더 크게 다시 만든다.")
        for _ in range(3):                                         # an added outline grows the sprite by 2
            cell = max(1.0, (y1 - y0) / max(2, target))
            sprite, how, agree = read(cell)
            if sprite.shape[0] <= planned:
                break
            target -= sprite.shape[0] - planned
    rows, cols = sprite.shape
    out = to_rgba(sprite, K, pal)

    if a.action:
        if a.frame is None:
            die("--action 에는 --frame N 이 필요")
        w, h, r = frame_canvas(rule["h"])
        dest = root / "sprites" / a.cls / a.id / a.action / f"{a.frame:02d}.png"
        lock = a.lock if a.lock != "auto" else ("head" if a.action in ("idle", "walk", "run") else "feet")
        head_at = None
        if lock == "head":
            # where the head sits over the root in the approved still, so every action shares one body position
            still = root / "sprites" / a.cls / f"{a.id}.png"
            lead = 0.0
            if still.exists():
                sop = np.asarray(Image.open(still).convert("RGBA"))[..., 3] > 0
                lead = head_x(sop) - feet_x(sop)
            head_at = r[0] + lead
        centre_at = (r[0], r[1] - rule["h"] / 2) if lock == "centre" else None
        save_png(on_canvas(out, w, h, r, dy=a.dy, head_at=head_at, centre_at=centre_at), dest)
    else:
        dest = root / "sprites" / a.cls / f"{a.id}.png"
        save_png(out, dest)
        meta = {"source": str(src), "sha256": hashlib.sha256(src.read_bytes()).hexdigest(), "cell": round(cell, 4),
                "path": path, "rows": rows, "cols": cols, "planned": planned, "outline": how,
                "cell_agreement": round(agree, 2), **info}
        dest.with_suffix(".fit.json").write_text(json.dumps(meta, indent=2) + "\n")

    # review: the source beside the result on a dark and a light ground
    k = max(1, min(12, 240 // rows))
    big = scaled(out, k)
    sv = Image.fromarray(rgba[y0:y1, x0:x1], "RGBA")
    sv = sv.resize((max(1, round(sv.width * big.height / sv.height)), big.height), Image.LANCZOS)
    sheet = Image.new("RGB", (sv.width + big.width * 2 + 40, big.height + 20), "#1a1c2c")
    sheet.paste(Image.new("RGB", (big.width + 10, big.height + 20), "#d8dbe2"), (sv.width + big.width + 30, 0))
    sheet.paste(sv.convert("RGB"), (10, 10))
    sheet.paste(big, (sv.width + 20, 10), big)
    sheet.paste(big, (sv.width + big.width + 35, 10), big)
    review = root / "review" / f"fit-{a.id}{'-' + a.action + '-%02d' % a.frame if a.action else ''}.png"
    review.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(review)
    warn = []
    if rule["rule"] == "max" and a.height and rows > a.height + tol:
        warn.append(f"계획한 {a.height}px보다 큰 {rows}px로 그려져 옴 (클래스 최대 {rule['h']}px 안이라 픽셀은 그대로 둠): 라인업에서 크기가 맞는지 본다")
    if rule["rule"] == "exact" and abs(rows - planned) > tol and not a.action:    # a pose may crouch or reach up
        warn.append(f"키가 {rows}px로 계획 {planned}px와 다름: audit에서 실패한다")
    if path == "size" and "grid_rows" in info:
        warn.append(f"원본 격자는 {info['grid_rows']}줄이라 계획 {planned}줄에 맞춰 다시 읽음: 디테일이 뭉개졌는지 review를 본다")
    if path == "size" and grid["cell"] is None and not like and a.cell == "auto" and cell > 1.5:
        warn.append("격자 없는 그림을 크기로 줄임: 눈·작은 디테일이 사라졌는지 review를 본다")
    if agree < 0.62:
        warn.append(f"원본이 {rows}줄에 담기엔 너무 세밀함(칸 일치 {round(agree * 100)}%): 후처리로는 못 고친다. "
                    "더 단순하고 큼직한 형태로 다시 생성하거나 더 큰 클래스로 계획한다")
    print(json.dumps({"out": str(dest), "review": str(review), "path": path, "cell": round(cell, 3),
                      "grid_contrast": grid["contrast"], "rows": rows, "cols": cols, "planned": planned,
                      "outline": how, "cell_agreement": round(agree, 2), "colors": int(len(np.unique(sprite[sprite != K]))), **info,
                      "warnings": warn}, ensure_ascii=False))


# ----------------------------------------------------------------------------- plate

def cmd_plate(a):
    """A whole picture (a background) brought down to game pixels on the bible's palette: no keying, no outline.
    Each game pixel takes the most common palette colour of its patch of the picture."""
    bible, root = load_bible(a.bible)
    pal = bible_palette(bible)
    K = len(pal)
    try:
        tw, th = (int(v) for v in a.size.lower().split("x"))
    except ValueError:
        die("--size 는 480x180 같은 형식")
    src = Image.open(a.input).convert("RGB")
    sw, sh = src.size
    scale = max(tw / sw, th / sh)                       # cover, then cut what hangs over
    cw, chh = tw / scale, th / scale
    gy = {"top": 0.0, "center": 0.5, "bottom": 1.0}[a.gravity]
    x0, y0 = (sw - cw) / 2, (sh - chh) * gy
    crop = np.asarray(src.crop((round(x0), round(y0), round(x0 + cw), round(y0 + chh))))
    if crop.shape[0] < th or crop.shape[1] < tw:
        die(f"원본이 {tw}x{th}보다 작음: 픽셀 아트는 키울 수 없다")
    idx = nearest_index(crop, pal)
    cells, agree = read_cells(idx, K, crop.shape[1] / tw, crop.shape[0] / th, 0.0, 0.0)
    cells = cells[:th, :tw]
    if a.colors:
        cells = limit_colours(cells, K, pal, a.colors)
    out = to_rgba(cells, K, pal)
    dest = root / "plates" / f"{a.id}.png"
    save_png(out, dest)
    k = max(1, 960 // tw)
    review = root / "review" / f"plate-{a.id}.png"
    review.parent.mkdir(parents=True, exist_ok=True)
    scaled(out, k).convert("RGB").save(review)
    print(json.dumps({"out": str(dest), "size": [int(out.shape[1]), int(out.shape[0])], "cell": round(crop.shape[1] / tw, 2),
                      "cell_agreement": round(agree, 2), "colors": int(len(np.unique(cells))), "review": str(review)}))


# ----------------------------------------------------------------------------- preset motion

BAYER = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]])


def cmd_motion(a):
    bible, root = load_bible(a.bible)
    rule = class_rule(bible, a.cls)
    src = root / "sprites" / a.cls / f"{a.id}.png"
    if not src.exists():
        die(f"승인된 정지 스프라이트가 없음: {src}")
    base = np.asarray(Image.open(src).convert("RGBA")).copy()
    hgt = base.shape[0]
    if hgt > rule["h"] + bible.get("size_tolerance", 1):
        die(f"{src}의 키 {hgt}px가 클래스 {a.cls}의 {rule['h']}px를 넘음: 먼저 audit을 통과시킨다")
    w, h, r = frame_canvas(rule["h"])
    spec = bible["motion"]["actions"].get(a.preset, {})
    n = a.frames or spec.get("frames") or 4
    amp = max(1, hgt // 16)
    pal = bible_palette(bible)
    light = pal[int(oklab(pal)[:, 0].argmax())]

    def squash(img: np.ndarray, px: int = 1) -> np.ndarray:
        """The upper body sinks by px: same pixels, the rows at the waist are covered."""
        cut = int(hgt * 0.55)
        out = img.copy()
        out[px:cut + px] = img[:cut]
        out[:px] = 0
        return out

    frames, extra = [], {}
    if a.preset == "idle":
        frames = [(base if i < (n + 1) // 2 else squash(base), 0, 0) for i in range(n)]
    elif a.preset == "hop":
        for i in range(n):
            t = i / n
            lift = round(16 * amp * t * (1 - t)) if i else 0
            frames.append((squash(base) if i == 0 else base, 0, -lift))
    elif a.preset == "attack":
        n = max(n, 4)
        hit = min(spec.get("hit_frame", 2), n - 2)
        for i in range(n):
            if i < hit:
                dx, img = -amp, squash(base) if i == hit - 1 else base       # wind-up, away from the blow
            elif i == hit:
                dx, img = 3 * amp, base                                       # the release frame
            else:
                dx, img = round(3 * amp * (1 - (i - hit) / (n - 1 - hit))), base
            frames.append((img, dx, 0))
        extra["hit_frame"] = hit
    elif a.preset == "hurt":
        flash = base.copy()
        inner = (flash[..., 3] > 0) & ~edge_of(flash[..., 3] > 0)
        flash[inner, :3] = light
        frames = [(flash, 0, 0), (base, -2 * amp, 0)] + [(base, -amp if i == 0 and n > 3 else 0, 0) for i in range(max(1, n - 2))]
    elif a.preset == "die":
        flash = base.copy()
        inner = (flash[..., 3] > 0) & ~edge_of(flash[..., 3] > 0)
        flash[inner, :3] = light
        frames = [(flash, 0, 0)]
        yy, xx = np.mgrid[0:hgt, 0:base.shape[1]]
        for i in range(1, n):
            img = base.copy()
            img[BAYER[yy % 4, xx % 4] < round(15 * i / n)] = 0
            sink = min(i, hgt // 4)
            out = np.zeros_like(img)
            out[sink:] = img[:hgt - sink]                                    # it sinks as it thins out
            frames.append((out, 0, 0))
    else:
        die(f"모르는 프리셋: {a.preset}")

    ddir = root / "sprites" / a.cls / a.id / a.preset
    if ddir.exists() and not a.force:
        die(f"{ddir}가 이미 있음 (--force로 덮어씀)")
    ddir.mkdir(parents=True, exist_ok=True)
    for old in ddir.glob("*.png"):
        old.unlink()
    ref_op = base[..., 3] > 0
    fx = feet_x(ref_op)
    for i, (img, dx, dy) in enumerate(frames):
        out = np.zeros((h, w, 4), dtype=np.uint8)
        x0, y0 = r[0] - fx + dx, r[1] - (hgt - 1) + dy
        if x0 < 0 or y0 < 0 or x0 + img.shape[1] > w:
            die("프리셋 동작이 캔버스를 벗어남")
        out[y0:y0 + hgt, x0:x0 + img.shape[1]] = img
        save_png(out, ddir / f"{i:02d}.png")
    k = max(1, min(8, 160 // h))
    strip = Image.new("RGB", (len(frames) * (w * k + 4) + 4, h * k + 8), "#1a1c2c")
    for i in range(len(frames)):
        f = Image.open(ddir / f"{i:02d}.png").resize((w * k, h * k), Image.NEAREST)
        strip.paste(f, (4 + i * (w * k + 4), 4), f)
    review = root / "review" / f"motion-{a.id}-{a.preset}.png"
    review.parent.mkdir(parents=True, exist_ok=True)
    strip.save(review)
    print(json.dumps({"frames": len(frames), "dir": str(ddir), "canvas": [w, h], "root": list(r),
                      "review": str(review), **extra}))


# ----------------------------------------------------------------------------- ruler

def cmd_ruler(a):
    """An approved sprite, enlarged by a whole number on a flat key colour: the picture an image model is
    shown so that the next character comes back with the same pixel size, build and line."""
    bible, root = load_bible(a.bible)
    src = root / "sprites" / a.cls / f"{a.id}.png"
    if not src.exists():
        die(f"승인된 스프라이트가 없음: {src}")
    rgba = np.asarray(Image.open(src).convert("RGBA"))
    k = max(1, min(a.size * 3 // 4 // rgba.shape[0], a.size * 3 // 4 // rgba.shape[1]))
    lab = oklab(rgba[rgba[..., 3] > 0][:, :3])
    keys = {"#ff00ff": oklab(np.array(hex_rgb("#ff00ff"), dtype=np.uint8)), "#00ff00": oklab(np.array(hex_rgb("#00ff00"), dtype=np.uint8))}
    key = max(keys, key=lambda c: float(np.sqrt(((lab - keys[c]) ** 2).sum(-1)).min()))   # the key furthest from the sprite
    canvas = Image.new("RGB", (a.size, a.size), key)
    big = scaled(rgba, k)
    canvas.paste(big, ((a.size - big.width) // 2, (a.size - big.height) // 2), big)
    out = root / "review" / f"ruler-{a.id}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out)
    print(json.dumps({"ruler": str(out), "cell": k, "key": key, "rows": int(rgba.shape[0]),
                      "use": f"이 그림을 참조 이미지로 붙이고, 결과는 `fit --cell {k} --bg '{key}'` 로 읽는다"}, ensure_ascii=False))


# ----------------------------------------------------------------------------- audit

def block_size(rgba: np.ndarray) -> int:
    """8 for a sprite saved at 8x: every 8x8 block is one colour. 1 is real 1x art."""
    h, w = rgba.shape[:2]
    for k in (8, 6, 5, 4, 3, 2):
        if h % k or w % k or h // k < 4:
            continue
        b = rgba.reshape(h // k, k, w // k, k, 4)
        if (b == b[:, :1, :, :1]).all():
            return k
    return 1


def check_image(rgba: np.ndarray, bible: dict, pal: np.ndarray, rule: dict | None) -> tuple[list, dict]:
    issues = []
    al = rgba[..., 3]
    op = al > 0
    stats = {"w": int(rgba.shape[1]), "h": int(rgba.shape[0])}
    if not op.any():
        return [("FAIL", "empty", "보이는 픽셀이 없음")], stats
    ys, xs = np.where(op.any(1))[0], np.where(op.any(0))[0]
    vis = rgba[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1]
    stats.update(visible_h=int(vis.shape[0]), visible_w=int(vis.shape[1]), bottom=int(ys[-1]))
    partial = int(((al > 0) & (al < 255)).sum())
    if partial:
        issues.append(("FAIL", "partial_alpha", f"반투명 픽셀 {partial}개 (알파는 0 또는 255만)"))
    k = block_size(vis)
    if k > 1:
        issues.append(("FAIL", "pixel_size", f"픽셀 한 칸이 {k}x{k}: 1x로 저장하고 엔진에서 정수 배율로 키운다"))
    px = rgba[op][:, :3].astype(np.uint32)
    packed = (px[:, 0] << 16) | (px[:, 1] << 8) | px[:, 2]
    palp = (pal[:, 0].astype(np.uint32) << 16) | (pal[:, 1].astype(np.uint32) << 8) | pal[:, 2]
    off = int((~np.isin(packed, palp)).sum())
    if off:
        issues.append(("FAIL", "off_palette", f"팔레트 밖 픽셀 {off}개 ({off * 100 // len(packed)}%)"))
    ncol = int(len(np.unique(packed)))
    stats["colors"] = ncol
    if ncol > bible.get("max_colors_per_sprite", 16):
        issues.append(("WARN", "colors", f"{ncol}색 사용 (권장 {bible['max_colors_per_sprite']}색 이하)"))
    if rule:
        tol, vh = bible.get("size_tolerance", 1), vis.shape[0]
        if rule["rule"] == "exact" and abs(vh - rule["h"]) > tol:
            issues.append(("FAIL", "height", f"키 {vh}px, 바이블은 {rule['h']}px (±{tol})"))
        if rule["rule"] == "max" and vh > rule["h"]:
            issues.append(("FAIL", "height", f"키 {vh}px, 이 클래스의 최대는 {rule['h']}px"))
    if bible["outline"]["mode"] == "solid":
        e = edge_of(vis[..., 3] > 0)
        line = np.array(hex_rgb(bible["outline"]["color"]), dtype=np.uint8)
        share = float((vis[e][:, :3] == line).all(1).mean())
        stats["outline_share"] = round(share, 2)
        if share < 0.9:
            issues.append(("WARN", "outline", f"가장자리의 {round(share * 100)}%만 외곽선 색 ({bible['outline']['color']})"))
    specks = int((op & (neighbours(op, eight=True) == 0)).sum())
    if specks:
        issues.append(("WARN", "specks", f"떠 있는 낱개 픽셀 {specks}개"))
    return issues, stats


def cmd_audit(a):
    bible, root = load_bible(a.bible)
    pal = bible_palette(bible)
    sdir = root / "sprites"
    results, lineup = [], []
    for cdir in sorted(p for p in sdir.iterdir() if p.is_dir()) if sdir.exists() else []:
        cls = cdir.name
        rule = bible["sizes"].get(cls)
        if rule is None:
            results.append({"asset": cls + "/", "issues": [("FAIL", "class", f"바이블에 없는 클래스 폴더: {cls}")]})
            continue
        for png in sorted(cdir.glob("*.png")):
            rgba = np.asarray(Image.open(png).convert("RGBA"))
            issues, stats = check_image(rgba, bible, pal, rule)
            results.append({"asset": f"{cls}/{png.stem}", "stats": stats, "issues": issues})
            lineup.append((cls, png.stem, rgba, rule, issues))
        for idir in sorted(p for p in cdir.iterdir() if p.is_dir()):
            for adir in sorted(p for p in idir.iterdir() if p.is_dir()):
                files = sorted(adir.glob("*.png"))
                if not files:
                    continue
                name = f"{cls}/{idir.name}/{adir.name}"
                issues, sizes, bottoms, heights, prev, dup = [], set(), [], [], None, 0
                for f in files:
                    rgba = np.asarray(Image.open(f).convert("RGBA"))
                    fi, st = check_image(rgba, bible, pal, None)
                    for sev, cid, msg in fi:
                        if cid in ("partial_alpha", "off_palette", "pixel_size"):
                            issues.append((sev, cid, f"{f.name}: {msg}"))
                    sizes.add(rgba.shape[:2])
                    if "bottom" in st:
                        bottoms.append(st["bottom"])
                        heights.append(st["visible_h"])
                    if prev is not None and prev.shape == rgba.shape and (prev == rgba).all():
                        dup += 1
                    prev = rgba
                if len(sizes) > 1:
                    issues.append(("FAIL", "canvas", f"프레임 캔버스 크기가 서로 다름: {sorted(sizes)}"))
                # a walk may lift the whole body by a pixel on the passing frame; more than that is sliding feet
                slack = 1 if adir.name in ("walk", "run") else 0
                if adir.name in GROUNDED and bottoms and max(bottoms) - min(bottoms) > slack:
                    issues.append(("FAIL", "feet", f"발 높이가 프레임마다 다름 (행 {min(bottoms)}~{max(bottoms)}): 발이 미끄러져 보인다"))
                want = bible["motion"]["actions"].get(adir.name, {}).get("frames")
                if want and want != len(files):
                    issues.append(("WARN", "frame_count", f"{len(files)}프레임, 바이블은 {want}"))
                if heights and adir.name in ("walk", "run") and max(heights) - min(heights) > max(2, rule["h"] // 8):
                    issues.append(("WARN", "height_drift", f"프레임 사이 키 차이 {max(heights) - min(heights)}px"))
                if dup and adir.name in ("walk", "run"):
                    issues.append(("WARN", "duplicates", f"연속으로 같은 프레임 {dup}쌍"))
                results.append({"asset": name, "stats": {"frames": len(files)}, "issues": issues})

    fails = sum(1 for r in results for i in r["issues"] if i[0] == "FAIL")
    warns = sum(1 for r in results for i in r["issues"] if i[0] == "WARN")
    review = root / "review"
    review.mkdir(parents=True, exist_ok=True)
    sheet = draw_lineup(lineup, bible, pal)
    if sheet:
        sheet.save(review / "lineup.png")
    (review / "audit.json").write_text(json.dumps(
        {"status": "fail" if fails else "warn" if warns else "pass", "fails": fails, "warns": warns,
         "results": [{**r, "issues": [list(i) for i in r["issues"]]} for r in results]},
        indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for r in results:
        mark = "FAIL" if any(i[0] == "FAIL" for i in r["issues"]) else "WARN" if r["issues"] else "ok  "
        st = r.get("stats", {})
        size = f"{st.get('visible_w', '')}x{st.get('visible_h', '')}" if "visible_h" in st else f"{st.get('frames', '')}f"
        print(f"{mark} {r['asset']:<34} {size:>8}")
        for sev, cid, msg in r["issues"]:
            print(f"       {sev} {cid}: {msg}")
    print(json.dumps({"status": "fail" if fails else "warn" if warns else "pass", "assets": len(results),
                      "fails": fails, "warns": warns, "lineup": str(review / "lineup.png") if sheet else None,
                      "report": str(review / "audit.json")}))
    sys.exit(1 if fails else 0)


def draw_lineup(items: list, bible: dict, pal: np.ndarray) -> Image.Image | None:
    """Every still on one ground line, at one whole scale, on a dark and a light ground."""
    if not items:
        return None
    # the scale comes from the plan; a sprite far over its plan is cut off at the top, not allowed to shrink the rest
    tall = max(max(min(i[2].shape[0], i[3]["h"] * 3 // 2) for i in items), max(i[3]["h"] for i in items))
    k = max(1, min(8, 176 // tall))
    real = [i[2].shape[0] for i in items]
    items = [(c, n, r[-tall:], rule, iss) if r.shape[0] > tall else (c, n, r, rule, iss) for c, n, r, rule, iss in items]
    font = ImageFont.load_default()
    gap, pad, label = 14, 16, 30
    slots = [max(i[2].shape[1] * k, 8 * len(i[1]) + 8) for i in items]
    width = max(360, sum(slots) + gap * (len(items) + 1))
    band = tall * k + pad + label
    sw = max(6, min(18, (width - 2 * pad) // len(pal)))
    img = Image.new("RGB", (width, band * 2 + sw + 2 * pad), "#1a1c2c")
    d = ImageDraw.Draw(img)
    d.rectangle([0, band, width, band * 2], fill="#d8dbe2")
    for b, (ink, guide) in enumerate((("#c8ccd8", "#4a5070"), ("#30343c", "#9aa0b0"))):
        ground = b * band + pad + tall * k
        x = gap
        d.line([0, ground, width, ground], fill=guide)
        for (cls, name, rgba, rule, issues), slot, rh in zip(items, slots, real):
            top = ground - rule["h"] * k
            d.line([x, top, x + slot, top], fill="#e0a030" if rule["rule"] == "exact" else guide)
            sp = scaled(rgba, k)
            img.paste(sp, (x + (slot - sp.width) // 2, ground - sp.height), sp)
            bad = any(i[0] == "FAIL" for i in issues)
            d.text((x, ground + 3), name[: max(4, slot // 6)], fill="#ff5060" if bad else ink, font=font)
            d.text((x, ground + 15), f"{cls} {rh}px"[: max(6, slot // 6)], fill="#ff5060" if bad else guide, font=font)
            x += slot + gap
    for i, c in enumerate(pal):
        d.rectangle([pad + i * sw, band * 2 + pad, pad + (i + 1) * sw - 1, band * 2 + pad + sw - 1], fill=tuple(int(v) for v in c))
    return img


# ----------------------------------------------------------------------------- qa

def style_stats(rgba: np.ndarray) -> dict:
    """What makes a sprite look like it belongs: how busy it is, how light, how saturated."""
    op = rgba[..., 3] > 0
    c = np.where(op, (rgba[..., 0].astype(np.int64) << 16) | (rgba[..., 1].astype(np.int64) << 8) | rgba[..., 2], -1)
    pairs = (op[:, :-1] & op[:, 1:]).sum() + (op[:-1] & op[1:]).sum()
    diff = ((c[:, :-1] != c[:, 1:]) & op[:, :-1] & op[:, 1:]).sum() + ((c[:-1] != c[1:]) & op[:-1] & op[1:]).sum()
    lab = oklab(rgba[op][:, :3])
    return {"colors": int(len(np.unique(c[op]))), "detail": round(float(diff / max(1, pairs)), 3),
            "light": round(float(lab[:, 0].mean()), 3), "chroma": round(float(np.hypot(lab[:, 1], lab[:, 2]).mean()), 3)}


def frame_change(a: np.ndarray, b: np.ndarray) -> float:
    """Share of the two frames' pixels that differ: 0 is a held frame, 1 a completely new picture."""
    either = (a[..., 3] > 0) | (b[..., 3] > 0)
    return float(((a != b).any(-1) & either).sum() / max(1, either.sum()))


def motion_checks(frames: list, action: str, spec: dict, right: bool) -> tuple[list, dict]:
    """Does the motion do what its action means? Facts first, then the checks that follow from them."""
    n = len(frames)
    ops = [f[..., 3] > 0 for f in frames]
    box = []
    for o in ops:
        ys, xs = np.where(o.any(1))[0], np.where(o.any(0))[0]
        box.append((int(ys[0]), int(ys[-1]), int(xs[0]), int(xs[-1]), float(np.where(o)[1].mean())))
    steps = [round(frame_change(frames[i], frames[i + 1]), 3) for i in range(n - 1)]
    loop = spec.get("loop", action in ("idle", "walk", "run", "hop"))
    seam = round(frame_change(frames[-1], frames[0]), 3)
    area = [int(o.sum()) for o in ops]
    reach = [b[3] if right else -b[2] for b in box]                   # how far forward the picture goes
    cx = [b[4] if right else -b[4] for b in box]
    top = [b[0] for b in box]
    moving = [v for v in steps if v > 0]
    med = float(np.median(moving)) if moving else 0.0
    hgt = box[0][1] - box[0][0] + 1
    jump = [max(abs(cx[i + 1] - cx[i]), abs(top[i + 1] - top[i]), abs(reach[i + 1] - reach[i])) for i in range(n - 1)]
    jmed = float(np.median([j for j in jump if j > 0])) if any(jump) else 0.0
    facts = {"frames": n, "loop": loop, "change_per_step": steps, "seam": seam if loop else None,
             "forward_reach": [r - reach[0] for r in reach], "lift": [top[0] - t for t in top],
             "body_shift": [round(c - cx[0], 1) for c in cx], "area": area}
    out = []
    if n == 1:
        facts["note"] = "single pose"                    # a held pose (a jump, a block): nothing to measure
        return [], facts
    if not moving:
        return [("FAIL", "still", "프레임이 전부 같음: 움직임이 없다")], facts
    if action in ("idle", "walk", "run", "hop") and area[0] and (max(area) - min(area)) / area[0] > 0.25:
        out.append(("WARN", "volume", f"프레임 사이 몸 면적이 {round((max(area) - min(area)) * 100 / area[0])}% 변함: 체격이 달라 보인다"))
    if loop:
        if seam == 0:
            out.append(("WARN", "loop_hold", "마지막 프레임이 첫 프레임과 같음: 반복할 때 한 박자 멈춘다"))
        elif seam > max(0.2, 2.5 * med):
            out.append(("WARN", "loop_seam", f"반복 이음매에서 튐: 끝→처음 변화 {round(seam * 100)}%, 보통 걸음은 {round(med * 100)}%"))
        big = [i for i, v in enumerate(jump) if v >= 3 and v > 3 * jmed]
        if big and action != "hop":                                # a hop leaves the ground fast by nature
            out.append(("WARN", "pop", f"프레임 {big[0]}→{big[0] + 1}에서 튐: 한 번에 {jump[big[0]]:.0f}px, 보통은 {jmed:.0f}px"))
    if action == "idle":
        sway, bob = max(abs(c - cx[0]) for c in cx), max(abs(t - top[0]) for t in top)
        if sway > 1.5 or bob > max(2, hgt // 10):
            out.append(("WARN", "idle_loud", f"idle이 요란함: 몸이 좌우 {sway:.0f}px, 위아래 {bob}px 움직인다 (숨쉬기는 1~2px)"))
    if action in ("walk", "run"):
        held = sum(1 for v in steps if v == 0)
        if held:
            out.append(("WARN", "held", f"같은 프레임이 {held}번 이어짐: 걸음이 끊긴다"))
        if n >= 4 and n % 2 == 0:
            half = n // 2
            iou = [float((ops[i] & ops[i + half]).sum() / max(1, (ops[i] | ops[i + half]).sum())) for i in range(half)]
            facts["half_cycle_iou"] = [round(v, 3) for v in iou]
            if min(iou) >= 0.95:                                   # frame i and its opposite have one silhouette
                out.append(("WARN", "half_cycle", f"앞 절반과 뒤 절반의 실루엣이 거의 같음(겹침 {round(min(iou) * 100)}% 이상): 두 다리가 번갈아 나오지 않고 같은 걸음이 두 번 반복된다"))
        if max(top) == min(top):
            out.append(("WARN", "no_bob", "머리 높이가 한 번도 안 변함: 미끄러지듯 걷는다"))
        heads = [head_x(o) for o in ops]
        facts["head_x"] = [round(v - heads[0], 1) for v in heads]
        if max(heads) - min(heads) > 1.5:
            out.append(("WARN", "head_sway", f"머리가 프레임마다 좌우로 {max(heads) - min(heads):.0f}px 움직임: 제자리 걸음에서 몸이 떨린다 (프레임 정렬을 머리 기준으로)"))
    if action == "hop" and max(facts["lift"]) < 1:
        out.append(("FAIL", "no_lift", "한 번도 떠오르지 않음"))
    if action == "attack":
        hit = spec.get("hit_frame")
        far = int(np.argmax(reach))
        if hit is None:
            out.append(("WARN", "no_hit_frame", "바이블에 hit_frame이 없음: 이펙트와 피해 시점을 맞출 수 없다"))
        elif hit >= n or reach[hit] < max(reach):
            out.append(("FAIL", "hit_frame", f"타격 프레임 {hit}이 가장 멀리 뻗은 프레임({far})이 아님: 이펙트와 피해가 어긋난다"))
        elif hit == 0:
            out.append(("WARN", "no_windup", "첫 프레임이 곧 타격: 준비 동작이 없어 가볍다"))
        elif min(cx[:hit]) >= cx[0] - 0.5 and min(reach[:hit]) >= reach[0] and max(steps[:hit]) < 0.05:
            out.append(("WARN", "no_windup", "타격 전에 반대쪽으로 빼는 준비 동작이 없음: 가볍게 느껴진다"))
    if action in ("attack", "hurt"):
        off = abs(feet_x(ops[-1]) - frames[0].shape[1] // 2)
        if off > 1 or box[-1][1] != frames[0].shape[0] - 1:
            out.append(("WARN", "no_recovery", f"마지막 프레임의 발이 제자리에서 {off}px 벗어남: 끝나고 idle로 넘어갈 때 튄다"))
    if action == "die" and area[-1] > 0.7 * area[0] and box[-1][1] - box[-1][0] > 0.7 * (box[0][1] - box[0][0]):
        out.append(("WARN", "still_standing", "끝까지 서 있음: 쓰러지거나 사라지지 않는다"))
    return out, facts


def cut_to_motion(frames: list, margin: int = 2) -> list:
    """The frames cropped to the box that all of them together fill: the canvas is mostly empty."""
    any_op = np.any([f[..., 3] > 0 for f in frames], axis=0)
    ys, xs = np.where(any_op.any(1))[0], np.where(any_op.any(0))[0]
    y0, y1 = max(0, ys[0] - margin), min(any_op.shape[0], ys[-1] + 1 + margin)
    x0, x1 = max(0, xs[0] - margin), min(any_op.shape[1], xs[-1] + 1 + margin)
    return [f[y0:y1, x0:x1] for f in frames]


def qa_sheet(still: np.ndarray | None, anchors: list, actions: list, pal_dark: str = "#1a1c2c") -> Image.Image:
    """One picture to judge an asset by: the still at 1x and enlarged on three grounds, its silhouette, the
    anchors beside it, then every action as numbered frames with all of them laid over one another."""
    font = ImageFont.load_default()
    rows = []
    if still is not None:
        k = max(1, min(8, 144 // still.shape[0]))
        parts = [scaled(still, 1)]
        for ground in ("#1a1c2c", "#6f7a8c", "#d8dbe2"):
            big = scaled(still, k)
            tile = Image.new("RGB", (big.width + 12, big.height + 12), ground)
            tile.paste(big, (6, 6), big)
            parts.append(tile)
        sil = still.copy()
        sil[sil[..., 3] > 0, :3] = (26, 28, 44)
        big = scaled(sil, k)
        tile = Image.new("RGB", (big.width + 12, big.height + 12), "#d8dbe2")
        tile.paste(big, (6, 6), big)
        parts.append(tile)
        for an in anchors:
            big = scaled(an, k)
            tile = Image.new("RGB", (big.width + 12, big.height + 12), "#2c3350")
            tile.paste(big, (6, 6), big)
            parts.append(tile)
        rows.append(("still: 1x, dark, mid, light, silhouette" + (", anchor" if anchors else ""), parts))
    for name, frames, facts in actions:
        frames = cut_to_motion(frames)
        fh, fw = frames[0].shape[:2]
        k = max(1, min(6, 132 // fh))
        parts = []
        for i, f in enumerate(frames):
            tile = Image.new("RGB", (fw * k, fh * k + 12), pal_dark)
            big = scaled(f, k)
            tile.paste(big, (0, 12), big)
            ImageDraw.Draw(tile).text((2, 0), str(i), fill="#e0a030", font=font)
            parts.append(tile)
        onion = Image.new("RGBA", (fw * k, fh * k + 12), pal_dark)
        for f in frames:
            big = scaled(f, k)
            big.putalpha(big.getchannel("A").point(lambda v: v * 90 // 255))
            onion.alpha_composite(big, (0, 12))
        ImageDraw.Draw(onion).text((2, 0), "all", fill="#73bed3", font=font)
        parts.append(onion.convert("RGB"))
        rows.append((f"{name}: {len(frames)} frames" + (", loop" if facts.get("loop") else ", one-shot"), parts))
    width = max(sum(p.width + 6 for p in parts) for _, parts in rows) + 6
    height = sum(max(p.height for p in parts) + 22 for _, parts in rows) + 6
    img = Image.new("RGB", (width, height), "#10121c")
    d, y = ImageDraw.Draw(img), 4
    for label, parts in rows:
        d.text((6, y), label, fill="#a8b5b2", font=font)
        x, tall = 6, max(p.height for p in parts)
        for p in parts:
            img.paste(p, (x, y + 14 + tall - p.height), p if p.mode == "RGBA" else None)
            x += p.width + 6
        y += tall + 22
    return img


def cmd_qa(a):
    bible, root = load_bible(a.bible)
    sdir = root / "sprites"
    right = bible.get("facing", "right") == "right"
    fps = bible["motion"]["fps"]
    intents = bible.get("assets", {})
    load = lambda p: np.asarray(Image.open(p).convert("RGBA"))

    anchors = []
    for p in bible.get("anchors", []):
        f = Path(p) if Path(p).exists() else root / p
        if f.exists():
            anchors.append((f.stem, load(f)))
    assets = []
    for cdir in sorted(p for p in sdir.iterdir() if p.is_dir()) if sdir.exists() else []:
        ids = {p.stem for p in cdir.glob("*.png")} | {p.name for p in cdir.iterdir() if p.is_dir()}
        for i in sorted(ids):
            if (a.cls and cdir.name != a.cls) or (a.id and i != a.id):
                continue
            assets.append((cdir.name, i))
    if not assets:
        die("QA할 에셋이 없음")
    stills = {(c, i): load(sdir / c / f"{i}.png") for c, i in assets if (sdir / c / f"{i}.png").exists()}
    if anchors:
        ref, ref_name = [style_stats(r) for _, r in anchors], "앵커"
    else:                                   # no approved anchor yet: the cast is compared with its own middle
        ref = [style_stats(load(p)) for p in sorted(sdir.glob("*/*.png"))]
        ref_name = "전체 중앙값"
    base = {k: float(np.median([r[k] for r in ref])) for k in ("colors", "detail", "light", "chroma")} if ref else None

    review = root / "review"
    review.mkdir(parents=True, exist_ok=True)
    results, fails, warns = [], 0, 0
    for cls, i in assets:
        issues, entry = [], {"asset": f"{cls}/{i}", "intent": intents.get(i, {}).get("intent")}
        still = stills.get((cls, i))
        if still is not None:
            st = style_stats(still)
            entry["style"], entry["reference"] = st, base
            if base and (len(ref) > 1 or anchors) and not any(n == i for n, _ in anchors):
                ratio = st["detail"] / max(1e-6, base["detail"])
                if ratio > 1.7 or ratio < 0.4:
                    issues.append(("WARN", "detail", f"디테일 밀도가 {ref_name}의 {ratio:.1f}배: {'더 촘촘해서' if ratio > 1 else '더 밋밋해서'} 다른 세계 것처럼 보인다"))
                if abs(st["light"] - base["light"]) > 0.2:
                    issues.append(("WARN", "light", f"밝기가 {ref_name}와 다름 ({st['light']} 대 {base['light']:.2f})"))
                if abs(st["chroma"] - base["chroma"]) > 0.07:
                    issues.append(("WARN", "chroma", f"채도가 {ref_name}와 다름 ({st['chroma']} 대 {base['chroma']:.3f})"))
                if st["colors"] > 1.8 * base["colors"] + 2:
                    issues.append(("WARN", "colors", f"색 수 {st['colors']}개, {ref_name}는 {base['colors']:.0f}개"))
            fj = sdir / cls / f"{i}.fit.json"
            if fj.exists():
                agree = json.loads(fj.read_text()).get("cell_agreement")
                if agree is not None and agree < 0.62:
                    issues.append(("WARN", "mushy", f"원본이 이 크기에 담기엔 너무 세밀했음(칸 일치 {round(agree * 100)}%): 얼굴과 손이 읽히는지 본다"))
        acts, entry["motions"] = [], {}
        adirs = sorted(p for p in (sdir / cls / i).iterdir() if p.is_dir()) if (sdir / cls / i).exists() else []
        for adir in adirs:
            files = sorted(adir.glob("*.png"))
            if not files:
                continue
            frames = [load(f) for f in files]
            if len({f.shape for f in frames}) > 1:
                issues.append(("FAIL", "canvas", f"{adir.name}: 프레임 캔버스 크기가 다름 (audit 먼저)"))
                continue
            spec = bible["motion"]["actions"].get(adir.name, {})
            mi, facts = motion_checks(frames, adir.name, spec, right)
            issues += [(sev, cid, f"{adir.name}: {msg}") for sev, cid, msg in mi]
            afps = spec.get("fps", fps)                            # an action may run at its own speed
            facts["fps"], facts["seconds"] = afps, round(len(frames) / afps, 2)
            facts["intent"] = intents.get(i, {}).get("motions", {}).get(adir.name)
            entry["motions"][adir.name] = facts
            acts.append((adir.name, frames, facts))
            shown = cut_to_motion(frames, margin=4)
            k = max(1, min(8, 240 // shown[0].shape[0]))
            gif = []
            for f in shown:
                g = Image.new("RGB", (f.shape[1] * k, f.shape[0] * k), "#2a2d3a")
                big = scaled(f, k)
                g.paste(big, (0, 0), big)
                gif.append(g)
            dur = [round(1000 / afps)] * len(gif)
            if not facts["loop"]:
                dur[-1] += 600                                     # a one-shot rests before it plays again
            gif[0].save(review / f"qa-{i}-{adir.name}.gif", save_all=True, append_images=gif[1:], duration=dur, loop=0)
        if still is None and not acts:
            continue
        sheet = qa_sheet(still, [r for n, r in anchors if n != i][:2], acts)
        sheet.save(review / f"qa-{i}.png")
        entry["sheet"] = str(review / f"qa-{i}.png")
        entry["gifs"] = [str(review / f"qa-{i}-{n}.gif") for n, _, _ in acts]
        entry["issues"] = [list(x) for x in issues]
        fails += sum(1 for x in issues if x[0] == "FAIL")
        warns += sum(1 for x in issues if x[0] == "WARN")
        results.append(entry)
        mark = "FAIL" if any(x[0] == "FAIL" for x in issues) else "WARN" if issues else "ok  "
        print(f"{mark} {cls}/{i:<24} {entry['sheet']}")
        for sev, cid, msg in issues:
            print(f"       {sev} {cid}: {msg}")
    status = "fail" if fails else "warn" if warns else "pass"
    (review / "qa.json").write_text(json.dumps({"status": status, "fails": fails, "warns": warns, "results": results},
                                               indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"status": status, "assets": len(results), "fails": fails, "warns": warns,
                      "compared_with": ref_name if base else None, "report": str(review / "qa.json"),
                      "next": "각 qa-<id>.png를 직접 열어 의도와 대조하고, GIF는 사용자에게 보여 준다"}, ensure_ascii=False))
    sys.exit(1 if fails else 0)


# ----------------------------------------------------------------------------- sheet

def cmd_sheet(a):
    bible, root = load_bible(a.bible)
    idir = root / "sprites" / a.cls / a.id
    acts = [(p.name, sorted(p.glob("*.png"))) for p in sorted(idir.iterdir()) if p.is_dir()] if idir.exists() else []
    acts = [(n, f) for n, f in acts if f]
    if not acts:
        die(f"프레임이 없음: {idir}/<action>/NN.png")
    first = Image.open(acts[0][1][0])
    fw, fh = first.size
    cols = max(len(f) for _, f in acts)
    sheet = Image.new("RGBA", (fw * cols, fh * len(acts)), (0, 0, 0, 0))
    fps = bible["motion"]["fps"]
    frames, tags, meta_actions, n = {}, [], {}, 0
    for row, (name, files) in enumerate(acts):
        spec = bible["motion"]["actions"].get(name, {})
        for i, f in enumerate(files):
            im = Image.open(f).convert("RGBA")
            if im.size != (fw, fh):
                die(f"{f}: 캔버스가 {fw}x{fh}가 아님. 먼저 audit을 통과시킨다.")
            sheet.paste(im, (i * fw, row * fh))
            frames[f"{a.id} {name} {i}"] = {"frame": {"x": i * fw, "y": row * fh, "w": fw, "h": fh},
                                            "sourceSize": {"w": fw, "h": fh}, "duration": round(1000 / spec.get("fps", fps))}
        tags.append({"name": name, "from": n, "to": n + len(files) - 1, "direction": "forward"})
        meta_actions[name] = {"fps": spec.get("fps", fps), "loop": spec.get("loop", name in ("idle", "walk", "run", "hop")),
                              **({"hit_frame": spec["hit_frame"]} if "hit_frame" in spec else {})}
        n += len(files)
    out = Path(a.out) if a.out else root / "export"
    out.mkdir(parents=True, exist_ok=True)
    sheet.save(out / f"{a.id}.png")
    r = (fw // 2, fh - 1)
    (out / f"{a.id}.json").write_text(json.dumps({
        "frames": frames,
        "meta": {"app": "pixel-director", "image": f"{a.id}.png", "size": {"w": sheet.width, "h": sheet.height},
                 "scale": "1", "frameTags": tags,
                 "pixel_director": {"frame": [fw, fh], "pivot": list(r), "facing": bible.get("facing", "right"),
                                    "actions": meta_actions}}}, indent=2) + "\n")
    print(json.dumps({"sheet": str(out / f"{a.id}.png"), "json": str(out / f"{a.id}.json"),
                      "frame": [fw, fh], "pivot": list(r), "actions": [n for n, _ in acts]}))


# ----------------------------------------------------------------------------- cli

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init", help="게임의 아트 바이블을 만든다")
    p.add_argument("--game", required=True)
    p.add_argument("--view", choices=["side", "topdown", "iso"], default="side")
    p.add_argument("--screen", default="320x180", help="게임의 논리 해상도")
    p.add_argument("--scale", type=int, default=4, help="화면 표시 배율 (정수)")
    p.add_argument("--tile", type=int, default=16)
    p.add_argument("--hero", type=int, default=32, help="주인공의 보이는 키(px, 외곽선 포함)")
    p.add_argument("--palette", default="apollo", help=f"{', '.join(PALETTES)} 또는 .hex 파일")
    p.add_argument("--outline", choices=["solid", "selout", "none"], default="solid")
    p.add_argument("--out", default="art")
    p.add_argument("--force", action="store_true")
    p.set_defaults(fn=cmd_init)

    p = sub.add_parser("fit", help="그림 한 장을 바이블 규격의 1x 스프라이트로")
    p.add_argument("input")
    p.add_argument("--class", dest="cls", required=True)
    p.add_argument("--id", required=True)
    p.add_argument("--height", type=int, help="이 에셋의 계획 키 (max 클래스에서 클래스 최대보다 작게)")
    p.add_argument("--action", help="모션 프레임으로 저장: sprites/<class>/<id>/<action>/NN.png")
    p.add_argument("--frame", type=int)
    p.add_argument("--dy", type=int, default=0, help="프레임을 세로로 옮김 (-1: 걷기의 모음 포즈를 1픽셀 띄움)")
    p.add_argument("--lock", choices=["auto", "feet", "head", "centre"], default="auto",
                   help="프레임을 무엇으로 정렬할지. auto: idle·walk·run은 머리, 나머지는 발. centre: 나는 것처럼 발이 없는 것")
    p.add_argument("--like", help="같은 캐릭터의 .fit.json: 그 칸 크기로 읽어 체격이 변하지 않게")
    p.add_argument("--cell", default="auto", help="원본에서 아트 픽셀 한 칸의 크기(px)")
    p.add_argument("--bg", default="auto", help="auto | alpha | #rrggbb")
    p.add_argument("--bg-tol", type=float, default=0.10)
    p.add_argument("--outline", choices=["auto", "keep", "recolor"], default="auto")
    p.add_argument("--keep-size", action="store_true", help="격자 그대로 읽고 크기가 다르면 실패")
    p.add_argument("--bible")
    p.set_defaults(fn=cmd_fit)

    p = sub.add_parser("motion", help="승인된 스프라이트에서 프리셋 모션 프레임")
    p.add_argument("--class", dest="cls", required=True)
    p.add_argument("--id", required=True)
    p.add_argument("--preset", required=True, choices=["idle", "hop", "attack", "hurt", "die"])
    p.add_argument("--frames", type=int)
    p.add_argument("--force", action="store_true")
    p.add_argument("--bible")
    p.set_defaults(fn=cmd_motion)

    p = sub.add_parser("plate", help="배경 그림 한 장을 게임 픽셀과 바이블 팔레트로")
    p.add_argument("input")
    p.add_argument("--id", required=True)
    p.add_argument("--size", required=True, help="게임 픽셀 크기, 예: 480x180")
    p.add_argument("--gravity", choices=["top", "center", "bottom"], default="center", help="넘치는 세로를 어디서 자를지")
    p.add_argument("--colors", type=int, help="쓸 색 수의 상한")
    p.add_argument("--bible")
    p.set_defaults(fn=cmd_plate)

    p = sub.add_parser("ruler", help="승인된 스프라이트를 이미지 모델에 보여 줄 기준 그림으로")
    p.add_argument("--class", dest="cls", required=True)
    p.add_argument("--id", required=True)
    p.add_argument("--size", type=int, default=1024)
    p.add_argument("--bible")
    p.set_defaults(fn=cmd_ruler)

    p = sub.add_parser("audit", help="모든 스프라이트를 바이블에 대어 본다")
    p.add_argument("--bible")
    p.set_defaults(fn=cmd_audit)

    p = sub.add_parser("qa", help="품질과 모션이 의도대로 나왔는지: 측정, QA 시트, GIF")
    p.add_argument("--class", dest="cls")
    p.add_argument("--id")
    p.add_argument("--bible")
    p.set_defaults(fn=cmd_qa)

    p = sub.add_parser("sheet", help="프레임을 스프라이트 시트와 JSON으로")
    p.add_argument("--class", dest="cls", required=True)
    p.add_argument("--id", required=True)
    p.add_argument("--out")
    p.add_argument("--bible")
    p.set_defaults(fn=cmd_sheet)

    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
