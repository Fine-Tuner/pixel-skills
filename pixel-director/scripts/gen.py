#!/usr/bin/env python3
"""pixel-director web image route: many sprites from one generated picture.

An image model in a browser (ChatGPT, then Gemini) is asked for ONE sheet that holds several sprites, with
the approved anchor sprite already sitting in the first cell. The anchor shows the model the pixel size,
outline and shading to follow, and when the picture comes back the anchor tells us how large one art pixel
is in it. This script does everything around the browser; the browser steps are in
references/web-image-route.md.

  gen.py plan    a job from a small JSON spec: template.png (grid + anchor), prompt.txt, job.json
  gen.py next    which provider to use now, or when to come back
  gen.py mark    record what happened: a job was sent or downloaded, a provider ran out until a time
  gen.py status  every job and provider
  gen.py slice   cut the downloaded sheet into its cells, measure the pixel size from the anchor,
                 and with --fit run px.py fit on every cell
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import px  # noqa: E402

PROVIDERS = {"chatgpt": "https://chatgpt.com/", "gemini": "https://gemini.google.com/app"}
ORDER = ["chatgpt", "gemini"]
KEYS = {"#ff00ff": "magenta", "#00ff00": "green"}


def now() -> datetime:
    return datetime.now().astimezone()


def gen_dir(root: Path) -> Path:
    d = root / "gen"
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_state(root: Path) -> dict:
    f = gen_dir(root) / "state.json"
    return json.loads(f.read_text()) if f.exists() else {"providers": {}}


def save_state(root: Path, st: dict):
    (gen_dir(root) / "state.json").write_text(json.dumps(st, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def load_job(root: Path, name: str) -> tuple[dict, Path]:
    d = gen_dir(root) / name
    if not (d / "job.json").exists():
        px.die(f"작업이 없음: {d}/job.json")
    return json.loads((d / "job.json").read_text(encoding="utf-8")), d


def save_job(d: Path, job: dict):
    (d / "job.json").write_text(json.dumps(job, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# ----------------------------------------------------------------------------- plan

def cmd_plan(a):
    bible, root = px.load_bible(a.bible)
    spec = json.loads(Path(a.spec).read_text(encoding="utf-8"))
    name = spec["job"]
    d = gen_dir(root) / name
    if (d / "job.json").exists() and not a.force:
        px.die(f"{d}가 이미 있음 (--force로 다시 만듦)")
    cols, rows = (int(v) for v in spec.get("grid", "3x2").lower().split("x"))
    w, h = (int(v) for v in spec.get("size", "1536x1024" if cols > rows else "1024x1024").lower().split("x"))
    cw, ch = w // cols, h // rows
    cells = list(spec["cells"])
    # approved sprites that sit in the first cells: the first one sets the style and the pixel size, the
    # others are there so that "the same character as cell 2" has something to point at
    anchors = list(spec.get("anchors") or ([spec["anchor"]] if spec.get("anchor") else []))
    anchor = anchors[0] if anchors else None
    if len(cells) + len(anchors) > cols * rows:
        px.die(f"칸이 모자람: {cols}x{rows} 격자에 {len(cells) + len(anchors)}개")
    if len(cells) + len(anchors) > 12:
        px.die("한 장에 12개까지: 칸이 작아지면 스프라이트가 흐려진다")
    for c in cells:
        px.class_rule(bible, c["class"])
        if not c.get("id") or not c.get("prompt"):
            px.die("각 칸에는 id, class, prompt가 필요")

    key, k, arows = "#ff00ff", None, None
    arts = []
    for an in anchors:
        src = root / "sprites" / f"{an}.png"
        if not src.exists():
            px.die(f"앵커 스프라이트가 없음: {src}")
        arts.append(np.asarray(Image.open(src).convert("RGBA")))
    if arts:
        arows = int(arts[0].shape[0])
        lab = np.concatenate([px.oklab(a_[a_[..., 3] > 0][:, :3]) for a_ in arts])
        far = {c: float(np.sqrt(((lab - px.oklab(np.array(px.hex_rgb(c), dtype=np.uint8))) ** 2).sum(-1)).min()) for c in KEYS}
        key = max(far, key=far.get)
        fill = float(spec.get("anchor_fill", 0.62))    # smaller leaves room for sprites taller than the anchor
        k = max(1, min(int(ch * fill) // max(a_.shape[0] for a_ in arts), int(cw * 0.8) // max(a_.shape[1] for a_ in arts)))
    base = px.hex_rgb(key)
    img = Image.new("RGB", (w, h), key)
    dr = ImageDraw.Draw(img)
    line = tuple(int(v * 0.9) for v in base)          # close enough to the key to be keyed out with it
    for i in range(1, cols):
        dr.line([i * cw, 0, i * cw, h], fill=line)
    for j in range(1, rows):
        dr.line([0, j * ch, w, j * ch], fill=line)
    ground = int(ch * 0.86)
    for i, art in enumerate(arts):
        big = px.scaled(art, k)
        img.paste(big, ((i % cols) * cw + (cw - big.width) // 2, (i // cols) * ch + ground - big.height), big)
    d.mkdir(parents=True, exist_ok=True)
    img.save(d / "template.png")

    slots, lines = [], []
    first = len(anchors)
    hero_h = arows or bible["sizes"]["hero"]["h"]
    cell_of = {an.split("/")[-1]: i + 1 for i, an in enumerate(anchors)}
    for n, c in enumerate(cells):
        idx = n + first
        rule = bible["sizes"][c["class"]]
        tall = c.get("height") or rule["h"]
        size = ""
        ref = cell_of.get(c["id"]) if anchors else None           # this cell is another pose of an anchor
        if ref is None and c.get("action") and anchors:
            ref = 1
        if ref:
            size = f" It is exactly as tall as the sprite in cell {ref}."
        elif anchor and abs(tall - hero_h) > 1:
            size = f" It is about {round(tall * 100 / hero_h)}% as tall as the sprite in cell 1."
        elif anchor:
            size = " It is exactly as tall as the sprite in cell 1."
        same = f" This is the SAME character as cell {ref}, same clothes and colours, only the pose changes:" if ref else ""
        lines.append(f"- Cell {idx + 1} (row {idx // cols + 1}, column {idx % cols + 1}):{same} {c['prompt'].strip().rstrip('.')}.{size}")
        slots.append({**c, "index": idx, "status": "pending"})
    facing = bible.get("facing", "right")
    if anchor:
        head = (f"The attached image is a sprite sheet template: a {cols} x {rows} grid of equal cells on a flat {KEYS[key]} "
                f"({key.upper()}) background. "
                + ("Cell 1 (top-left) already holds a finished pixel art sprite. Keep cell 1 exactly as it is " if first == 1 else
                   f"Cells 1 to {first} (the first {first} cells in reading order) already hold finished pixel art sprites. Keep those cells exactly as they are ")
                + "and draw one new sprite in each of these cells:")
        style = (f"- Follow cell 1 exactly: the same pixel size (every art pixel is one {k}x{k} square block, no smaller pixels, no smooth "
                 "gradients, no anti-aliasing), the same dark outline, the same shading, the same amount of detail. Do not draw the new sprites "
                 "with finer pixels than cell 1: count the blocks of cell 1 and use blocks of that size. The new sprites must look like they "
                 "were drawn by the same artist for the same game.")
    else:
        head = (f"The attached image is a sprite sheet template: a {cols} x {rows} grid of equal cells on a flat {KEYS[key]} "
                f"({key.upper()}) background. Draw one pixel art game sprite in each of these cells:")
        style = ("- Chunky retro pixel art with large, clearly visible square pixels, bold simple shapes, a dark 1-pixel outline, a small "
                 "palette, light from the top-left, no smooth gradients, no anti-aliasing. Every sprite uses the same pixel size and the same "
                 "style, as if drawn by one artist for one game. Characters are all the same height.")
    prompt = "\n".join([
        head, *lines, "", "Rules:", style,
        "- One sprite per cell, centred, full body, "
        + (f"drawn in {spec['view']}, feet on the same ground line" + (" as cell 1" if anchor else "") if spec.get("view")
           else "drawn from the same view angle and facing the same way as cell 1, feet on the same ground line as cell 1"
           if anchor else f"side view facing {facing}, feet on the same ground line")
        + ". Leave empty space around each sprite: nothing touches or crosses a cell edge.",
        f"- The background stays flat {KEYS[key]} {key.upper()} everywhere. No shadows, no floor, no glow, no text, no numbers, no borders, no extra objects.",
        "- Faces must survive at this pixel size: each eye is one or two whole art pixels, drawn as a solid dark block, never smaller than one art pixel.",
        "- Keep the image size and the grid layout of the template. Leave unused cells empty.",
    ])
    (d / "prompt.txt").write_text(prompt + "\n", encoding="utf-8")
    job = {"job": name, "status": "pending", "created": now().isoformat(timespec="seconds"), "grid": [cols, rows], "size": [w, h],
           "key": key, "anchor": anchor, "anchors": anchors, "anchor_rows": arows, "template_cell": k, "cells": slots, "history": []}
    save_job(d, job)
    print(json.dumps({"job": name, "template": str(d / "template.png"), "prompt": str(d / "prompt.txt"),
                      "sprites": len(slots), "grid": f"{cols}x{rows}", "key": key,
                      "attach": [str(d / "template.png")]}, ensure_ascii=False))


# ----------------------------------------------------------------------------- providers and jobs

def cmd_next(a):
    _, root = px.load_bible(a.bible)
    st = load_state(root)
    t, waits = now(), {}
    for p in ORDER:
        until = st["providers"].get(p, {}).get("exhausted_until")
        if until and datetime.fromisoformat(until) > t:
            waits[p] = until
            continue
        print(json.dumps({"provider": p, "url": PROVIDERS[p], "skipped": waits}, ensure_ascii=False))
        return
    soon = min(waits.values())
    print(json.dumps({"provider": None, "wait_until": soon, "skipped": waits,
                      "say": f"두 곳 모두 한도 소진. {soon} 이후에 이어서 한다. 대기 중인 작업은 그대로 남는다."}, ensure_ascii=False))
    sys.exit(3)


def cmd_mark(a):
    _, root = px.load_bible(a.bible)
    if a.provider and (a.exhausted_until or a.hours is not None or a.clear):
        st = load_state(root)
        if a.clear:
            st["providers"].pop(a.provider, None)
        else:
            until = datetime.fromisoformat(a.exhausted_until).astimezone() if a.exhausted_until else now() + timedelta(hours=a.hours)
            st["providers"][a.provider] = {"exhausted_until": until.isoformat(timespec="minutes"),
                                           "known": bool(a.exhausted_until), "note": a.note or ""}
        save_state(root, st)
    if a.job:
        job, d = load_job(root, a.job)
        if a.status:
            job["status"] = a.status
        job["history"].append({k: v for k, v in {"at": now().isoformat(timespec="seconds"), "status": a.status, "provider": a.provider,
                                                 "url": a.url, "image": a.image, "note": a.note}.items() if v})
        if a.url:
            job["conversation"] = a.url
        if a.provider and a.status in ("sent", "downloaded"):
            job["provider"] = a.provider
        if a.image:
            job["image"] = a.image
        save_job(d, job)
    cmd_status(a)


def cmd_status(a):
    _, root = px.load_bible(a.bible)
    st = load_state(root)
    jobs = []
    for f in sorted(gen_dir(root).glob("*/job.json")):
        j = json.loads(f.read_text(encoding="utf-8"))
        jobs.append({"job": j["job"], "status": j["status"], "provider": j.get("provider"), "sprites": len(j["cells"]),
                     "conversation": j.get("conversation"), "image": j.get("image")})
    print(json.dumps({"providers": st["providers"], "jobs": jobs}, indent=2, ensure_ascii=False))


# ----------------------------------------------------------------------------- slice

def label(mask: np.ndarray):
    try:
        from scipy import ndimage  # type: ignore
        lab, n = ndimage.label(mask, structure=np.ones((3, 3)))
        return lab, n, ndimage.find_objects(lab)
    except ImportError:
        return None, 0, None


def cmd_slice(a):
    bible, root = px.load_bible(a.bible)
    job, d = load_job(root, a.job)
    cols, rows = job["grid"]
    src = Path(a.image)
    rgba = np.asarray(Image.open(src).convert("RGBA"))
    H, W = rgba.shape[:2]
    mask, info = px.subject_mask(rgba, a.bg or job["key"], a.bg_tol, strays=False)
    lab, n, boxes = label(mask)
    owner = {}                                           # cell index -> mask of everything whose centre lies in it
    if lab is None:                                      # without scipy: cut on the grid itself
        for i in range(cols * rows):
            m = np.zeros_like(mask)
            y0, x0 = (i // cols) * H // rows, (i % cols) * W // cols
            m[y0:y0 + H // rows, x0:x0 + W // cols] = mask[y0:y0 + H // rows, x0:x0 + W // cols]
            if m.any():
                owner[i] = m
    else:
        area = np.bincount(lab.ravel())
        cy = np.bincount(lab.ravel(), weights=np.repeat(np.arange(H), W)) / np.maximum(area, 1)
        cx = np.bincount(lab.ravel(), weights=np.tile(np.arange(W), H)) / np.maximum(area, 1)
        cell_of = np.full(n + 1, -1)
        for c in range(1, n + 1):
            if area[c] >= max(6, H * W * 0.00002):
                cell_of[c] = min(rows - 1, int(cy[c] * rows / H)) * cols + min(cols - 1, int(cx[c] * cols / W))
        for i in range(cols * rows):
            m = np.isin(lab, np.where(cell_of == i)[0])
            if m.any():
                owner[i] = px.drop_strays(m)[0]

    cdir = d / "cells"
    cdir.mkdir(exist_ok=True)

    def cut(i: int, path: Path) -> tuple[int, int] | None:
        if i not in owner:
            return None
        m = owner[i]
        ys, xs = np.where(m.any(1))[0], np.where(m.any(0))[0]
        y0, y1, x0, x1 = ys[0], ys[-1] + 1, xs[0], xs[-1] + 1
        out = rgba[y0:y1, x0:x1].copy()
        out[..., 3] = np.where(m[y0:y1, x0:x1], 255, 0)
        px.save_png(out, path)
        return int(y1 - y0), int(x1 - x0)

    measured, warn = None, []
    if job.get("anchor"):
        got = cut(0, cdir / "_anchor.png")
        if got is None:
            warn.append("1번 칸의 앵커가 돌아온 그림에 없음: 모델이 템플릿을 무시했다. 칸 크기를 자동으로 찾는다")
        else:
            measured = got[0] / job["anchor_rows"]
            want = job["template_cell"] * H / job["size"][1]
            if abs(measured - want) / want > 0.12:
                warn.append(f"앵커가 다시 그려졌거나 크기가 바뀜: 한 칸이 {measured:.1f}px (템플릿대로면 {want:.1f}px)")
    if not job.get("anchor"):
        # no anchor to measure: each sprite is read for its own grid and the sheet takes the middle value, so all
        # of them share one pixel size (the sprites of one picture are drawn alike but not on one global lattice)
        found = []
        for c in job["cells"]:
            if c["index"] in owner:
                m = owner[c["index"]]
                ys, xs = np.where(m.any(1))[0], np.where(m.any(0))[0]
                part = rgba[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1, :3].copy()
                part[~m[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1]] = px.hex_rgb(job["key"])
                g = px.find_cell(part)
                if g["cell"]:
                    found.append(g["cell"])
        if found:
            measured = float(np.median(found))
            if max(found) / min(found) > 1.25:
                warn.append(f"칸마다 찾은 픽셀 크기가 서로 다름({min(found):.1f}~{max(found):.1f}px): 중앙값 {measured:.1f}px로 읽는다. slices와 fit review를 본다")
        else:
            warn.append("시트에서 칸 크기를 찾지 못함: 스프라이트마다 따로 찾는다 (픽셀 크기가 달라질 수 있다)")
    done, missing = [], []
    for c in job["cells"]:
        name = c["id"] + (f"_{c['action']}{c['frame']:02d}" if c.get("action") else "")
        got = cut(c["index"], cdir / f"{name}.png")
        if got is None:
            missing.append(name)
            c["status"] = "missing"
            continue
        c["status"], c["file"] = "sliced", str(cdir / f"{name}.png")
        done.append((c, name, got))

    # one picture of what was cut, to look at before anything is fitted
    font = ImageFont.load_default()
    th = 160
    tiles = []
    for c, name, _ in done:
        im = Image.open(cdir / f"{name}.png")
        im = im.resize((max(1, im.width * th // im.height), th), Image.LANCZOS)
        t = Image.new("RGB", (max(im.width, 8 * len(name)) + 12, th + 26), "#1a1c2c")
        t.paste(im, (6, 6), im)
        ImageDraw.Draw(t).text((6, th + 10), name, fill="#c8ccd8", font=font)
        tiles.append(t)
    if tiles:
        sheet = Image.new("RGB", (sum(t.width + 6 for t in tiles) + 6, th + 38), "#10121c")
        x = 6
        for t in tiles:
            sheet.paste(t, (x, 6))
            x += t.width + 6
        sheet.save(d / "slices.png")

    fits = []
    if a.fit:
        script = str(Path(__file__).resolve().parent / "px.py")
        for c, name, _ in done:
            cmd = [sys.executable, script, "fit", str(cdir / f"{name}.png"), "--class", c["class"], "--id", c["id"], "--bg", "alpha"]
            if measured:
                cmd += ["--cell", f"{measured:.3f}"]
            if c.get("height"):
                cmd += ["--height", str(c["height"])]
            if c.get("action"):
                cmd += ["--action", c["action"], "--frame", str(c["frame"])]
            if c.get("lock"):
                cmd += ["--lock", c["lock"]]
            if c.get("dy"):
                cmd += ["--dy", str(c["dy"])]
            if a.bible:
                cmd += ["--bible", a.bible]
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode == 0:
                out = json.loads(r.stdout.strip().splitlines()[-1])
                c["status"] = "fitted"
                fits.append({"id": name, "out": out["out"], "rows": out["rows"], "path": out["path"],
                             "cell_agreement": out["cell_agreement"], "warnings": out["warnings"]})
            else:
                c["status"] = "fit_failed"
                fits.append({"id": name, "error": r.stderr.strip().splitlines()[-1] if r.stderr.strip() else "fit failed"})
    job["status"] = "fitted" if a.fit and all(c["status"] == "fitted" for c in job["cells"]) else "sliced"
    job["image"] = str(src)
    job["history"].append({"at": now().isoformat(timespec="seconds"), "status": job["status"], "image": str(src)})
    save_job(d, job)
    print(json.dumps({"job": job["job"], "status": job["status"], "returned_size": [W, H], "cell_px": round(measured, 3) if measured else None,
                      "sliced": [n for _, n, _ in done], "missing": missing,
                      "rows": {n: round(g[0] / measured) for _, n, g in done} if measured else None, "review": str(d / "slices.png") if tiles else None,
                      "fits": fits, "warnings": warn,
                      "next": "slices.png과 각 fit review를 열어 본 뒤 px.py audit, px.py qa" if a.fit else "slices.png을 확인하고 --fit"},
                     ensure_ascii=False))
    sys.exit(1 if missing or any("error" in f for f in fits) else 0)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan", help="작업 하나: 템플릿과 프롬프트")
    p.add_argument("--spec", required=True,
                   help="job, grid, size?, anchor 또는 anchors[], anchor_fill?, view?, cells[{id, class, prompt, height?, action?, frame?}]")
    p.add_argument("--force", action="store_true")
    p.add_argument("--bible")
    p.set_defaults(fn=cmd_plan)
    p = sub.add_parser("next", help="지금 쓸 곳, 또는 기다릴 시각 (둘 다 소진이면 종료 코드 3)")
    p.add_argument("--bible")
    p.set_defaults(fn=cmd_next)
    p = sub.add_parser("mark", help="일어난 일을 적는다")
    p.add_argument("--job")
    p.add_argument("--status", choices=["pending", "sent", "downloaded", "failed"])
    p.add_argument("--provider", choices=ORDER)
    p.add_argument("--url", help="이 작업을 보낸 대화의 주소: 나중에 돌아와 결과를 받는다")
    p.add_argument("--image")
    p.add_argument("--exhausted-until", help="한도가 풀리는 시각 (ISO, 예: 2026-12-18T21:30)")
    p.add_argument("--hours", type=float, help="풀리는 시각을 모를 때: 지금부터 몇 시간")
    p.add_argument("--clear", action="store_true", help="이 provider의 소진 표시를 지운다")
    p.add_argument("--note")
    p.add_argument("--bible")
    p.set_defaults(fn=cmd_mark)
    p = sub.add_parser("status", help="모든 작업과 provider 상태")
    p.add_argument("--bible")
    p.set_defaults(fn=cmd_status)
    p = sub.add_parser("slice", help="받은 시트를 칸별로 자르고 --fit이면 규격에 맞춘다")
    p.add_argument("--job", required=True)
    p.add_argument("--image", required=True)
    p.add_argument("--fit", action="store_true")
    p.add_argument("--bg", help="기본은 작업의 키 색")
    p.add_argument("--bg-tol", type=float, default=0.10)
    p.add_argument("--bible")
    p.set_defaults(fn=cmd_slice)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
