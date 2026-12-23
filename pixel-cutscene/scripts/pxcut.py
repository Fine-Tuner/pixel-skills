"""pxcut: 코드로 그리는 도트 컷신 엔진.

벡터 모양을 저해상도(기본 384x216) 격자에 안티에일리어싱 없이 찍고,
숏(shot) 단위 타임라인으로 묶어 프레임/MP4/GIF/검수 시트를 낸다.
의존성: numpy, Pillow, ffmpeg(내보내기용).

핵심 개념
- 좌표는 "월드" 좌표. 카메라와 파츠 변환(c.xf)이 화면 픽셀로 옮긴다.
  회전하거나 확대해도 매 프레임 1x 격자에 새로 찍으므로 픽셀 크기가 섞이지 않는다.
- c.fill(경로, 색) 은 찍은 영역의 마스크를 돌려준다. 그 마스크를 clip 으로 넘겨
  그림자/하이라이트를 "모양 안쪽에만" 얹는 것이 셀 셰이딩의 기본이다.
- c.edge(mask, dx, dy) 는 마스크에서 (dx,dy) 쪽 가장자리 띠를 돌려준다.
  빛 반대쪽에 그림자 띠, 빛 쪽에 림라이트 띠를 자동으로 얻는다.
- 포즈는 on(f, 2) 로 2프레임씩(12fps) 끊고, 카메라는 24fps 로 움직인다.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
from contextlib import contextmanager

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

# ----------------------------------------------------------------------------
# 색
# ----------------------------------------------------------------------------
_COL_CACHE: dict = {}


def col(c):
    """'#rrggbb' 또는 (r,g,b) -> float32 배열."""
    if isinstance(c, np.ndarray):
        return c
    key = c
    if key in _COL_CACHE:
        return _COL_CACHE[key]
    if isinstance(c, str):
        s = c.lstrip("#")
        v = np.array([int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)], np.float32)
    else:
        v = np.array(c[:3], np.float32)
    _COL_CACHE[key] = v
    return v


def mix(a, b, t):
    return col(a) * (1 - t) + col(b) * t


# ----------------------------------------------------------------------------
# 시간, 이징
# ----------------------------------------------------------------------------
def clamp(x, a=0.0, b=1.0):
    return a if x < a else b if x > b else x


def lerp(a, b, t):
    if isinstance(a, dict):
        return {k: lerp(a[k], b.get(k, a[k]), t) for k in a}
    if isinstance(a, (tuple, list)):
        return type(a)(lerp(x, y, t) for x, y in zip(a, b))
    return a + (b - a) * t


def ease(t, kind="io"):
    t = clamp(t)
    if kind == "lin":
        return t
    if kind == "in":
        return t * t * t
    if kind == "out":
        return 1 - (1 - t) ** 3
    if kind == "io":
        return 4 * t * t * t if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2
    if kind == "snap":  # 아주 빠르게 도착하고 멈춘다
        return 1 - (1 - t) ** 5
    if kind == "back":  # 목표를 살짝 지나쳤다가 돌아온다(오버슈트)
        c1, c3 = 1.70158, 2.70158
        return 1 + c3 * (t - 1) ** 3 + c1 * (t - 1) ** 2
    if kind == "antic":  # 반대쪽으로 살짝 당겼다가 출발(예비동작)
        c1, c3 = 1.70158, 2.70158
        return c3 * t * t * t - c1 * t * t
    if kind == "hold":
        return 0.0 if t < 1 else 1.0
    raise ValueError(kind)


def key(t, keys):
    """키프레임 보간. keys = [(시각, 값[, 이징])...]. 이징은 그 키에 '도착하는' 구간에 적용."""
    if t <= keys[0][0]:
        return keys[0][1]
    for i in range(1, len(keys)):
        t1 = keys[i][0]
        if t <= t1:
            t0, v0 = keys[i - 1][0], keys[i - 1][1]
            k = keys[i][2] if len(keys[i]) > 2 else "io"
            u = (t - t0) / max(1e-9, t1 - t0)
            return lerp(v0, keys[i][1], ease(u, k))
    return keys[-1][1]


def on(f, n=2):
    """프레임을 n 프레임 단위로 끊는다. on(f,2) = 2프레임 홀드(12fps 느낌)."""
    return (int(f) // n) * n


def rnd(*seed):
    """결정적 난수 0..1. 같은 seed 면 항상 같은 값(프레임 간 깜빡임 방지)."""
    h = 2166136261
    for s in seed:
        h = (h ^ (int(s * 1000) & 0xFFFFFFFF)) * 16777619 & 0xFFFFFFFF
        h ^= h >> 13
        h = h * 0x5BD1E995 & 0xFFFFFFFF
        h ^= h >> 15
    return (h & 0xFFFFFF) / 0xFFFFFF


def shake(f, f0, amp=3, dur=6, seed=0):
    """f0 프레임에서 시작해 dur 프레임 동안 줄어드는 정수 픽셀 흔들림."""
    d = f - f0
    if d < 0 or d >= dur:
        return (0, 0)
    k = amp * (1 - d / dur)
    sx = 1 if rnd(seed, d, 1) > 0.5 else -1
    sy = 1 if rnd(seed, d, 2) > 0.5 else -1
    return (int(round(sx * k * (0.5 + 0.5 * rnd(seed, d, 3)))),
            int(round(sy * k * (0.5 + 0.5 * rnd(seed, d, 4)))))


def burst(seed, n, age, speed=(1.5, 4.0), gravity=0.15, drag=0.93, life=(8, 18),
          ang=(0, 360), origin=(0, 0)):
    """폭발 입자. age(프레임) 시점의 (x, y, 수명비율 0..1, 번호) 목록."""
    out = []
    for i in range(n):
        lf = life[0] + (life[1] - life[0]) * rnd(seed, i, 5)
        if age < 0 or age > lf:
            continue
        a = math.radians(ang[0] + (ang[1] - ang[0]) * rnd(seed, i, 1))
        sp = speed[0] + (speed[1] - speed[0]) * rnd(seed, i, 2)
        # 감쇠가 있는 속도의 적분
        dist = sp * (1 - drag ** age) / (1 - drag)
        x = origin[0] + math.cos(a) * dist
        y = origin[1] + math.sin(a) * dist + 0.5 * gravity * age * age
        out.append((x, y, age / lf, i))
    return out


# ----------------------------------------------------------------------------
# 경로(다각형)
# ----------------------------------------------------------------------------
def ell(cx, cy, rx, ry=None, rot=0.0, n=40):
    ry = rx if ry is None else ry
    t = np.linspace(0, 2 * math.pi, n, endpoint=False)
    x, y = np.cos(t) * rx, np.sin(t) * ry
    if rot:
        r = math.radians(rot)
        x, y = x * math.cos(r) - y * math.sin(r), x * math.sin(r) + y * math.cos(r)
    return np.stack([x + cx, y + cy], 1)


def rect(x, y, w, h):
    return np.array([[x, y], [x + w, y], [x + w, y + h], [x, y + h]], float)


def quad(*pts):
    return np.array(pts, float)


def blob(pts, seg=8, closed=True):
    """점들을 지나는 부드러운 곡선(Catmull-Rom). 유기적인 모양은 전부 이걸로 그린다."""
    p = np.asarray(pts, float)
    n = len(p)
    out = []
    rng = range(n) if closed else range(n - 1)
    for i in rng:
        if closed:
            p0, p1, p2, p3 = p[(i - 1) % n], p[i], p[(i + 1) % n], p[(i + 2) % n]
        else:
            p0, p1, p2, p3 = p[max(i - 1, 0)], p[i], p[i + 1], p[min(i + 2, n - 1)]
        for s in range(seg):
            t = s / seg
            t2, t3 = t * t, t * t * t
            out.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2
                              + (-p0 + 3 * p1 - 3 * p2 + p3) * t3))
    if not closed:
        out.append(p[-1])
    return np.array(out)


def capsule(p0, p1, r0, r1=None, n=8):
    """두 점을 잇는 둥근 막대. r0, r1 이 다르면 한쪽이 가늘어진다(팔, 손가락)."""
    r1 = r0 if r1 is None else r1
    x0, y0 = p0
    x1, y1 = p1
    a = math.atan2(y1 - y0, x1 - x0)
    pts = []
    for i in range(n + 1):
        t = a + math.pi / 2 + math.pi * i / n
        pts.append((x0 + math.cos(t) * r0, y0 + math.sin(t) * r0))
    for i in range(n + 1):
        t = a - math.pi / 2 + math.pi * i / n
        pts.append((x1 + math.cos(t) * r1, y1 + math.sin(t) * r1))
    return np.array(pts)


def limb(pts, radii):
    """관절 점들을 잇는 막대 묶음(여러 다각형). c.fill 에 그대로 넘긴다."""
    return [capsule(pts[i], pts[i + 1], radii[i], radii[i + 1]) for i in range(len(pts) - 1)]


def wedge(cx, cy, a0, a1, r0, r1, n=6):
    """부채꼴 띠. 집중선, 빛줄기, 스미어 호에 쓴다. 각도는 도(degree)."""
    aa = np.radians(np.linspace(a0, a1, n))
    outer = [(cx + math.cos(a) * r1, cy + math.sin(a) * r1) for a in aa]
    inner = [(cx + math.cos(a) * r0, cy + math.sin(a) * r0) for a in aa[::-1]]
    return np.array(outer + inner)


def ik2(p0, p2, l1, l2, bend=1):
    """2관절 IK. 어깨 p0, 손 p2, 뼈 길이 l1/l2 -> 팔꿈치 위치. bend=±1 로 꺾이는 방향."""
    dx, dy = p2[0] - p0[0], p2[1] - p0[1]
    d = max(1e-6, min(math.hypot(dx, dy), l1 + l2 - 1e-3))
    a = math.acos(clamp((l1 * l1 + d * d - l2 * l2) / (2 * l1 * d), -1, 1))
    base = math.atan2(dy, dx)
    return (p0[0] + math.cos(base + bend * a) * l1, p0[1] + math.sin(base + bend * a) * l1)


def _mat(tx=0.0, ty=0.0, rot=0.0, sx=1.0, sy=None, pivot=(0, 0)):
    sy = sx if sy is None else sy
    r = math.radians(rot)
    c, s = math.cos(r), math.sin(r)
    px, py = pivot
    # T(tx,ty) * T(pivot) * R * S * T(-pivot)
    m = np.array([[c * sx, -s * sy, 0], [s * sx, c * sy, 0], [0, 0, 1]], float)
    m[0, 2] = px + tx - (m[0, 0] * px + m[0, 1] * py)
    m[1, 2] = py + ty - (m[1, 0] * px + m[1, 1] * py)
    return m


_BAYER = (np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]], np.float32) + 0.5) / 16


# ----------------------------------------------------------------------------
# 캔버스
# ----------------------------------------------------------------------------
class Canvas:
    def __init__(self, w=384, h=216, ss=4, bg=None):
        self.w, self.h, self.ss = w, h, ss
        self.rgb = np.zeros((h, w, 3), np.float32)
        self.a = np.zeros((h, w), np.float32)
        self.M = np.eye(3)
        self._stack = []
        self.rig = []         # QA 용 관절 기록(limb2, head_mark 가 채운다)
        self.ids = np.zeros((h, w), np.int16)  # 픽셀마다 어느 부위가 맨 위에 그려졌는지(살 QA 용)
        self.tags = {}        # 부위 이름 -> 번호
        self._tag = 0
        self.shake = (0, 0)   # 후처리: 화면 전체 정수 이동
        self.bars = 0         # 후처리: 레터박스 두께(px)
        self.bar_col = "#000000"
        if bg is not None:
            self.rgb[:] = col(bg)
            self.a[:] = 1

    # --- 변환 ---
    @contextmanager
    def xf(self, tx=0.0, ty=0.0, rot=0.0, sx=1.0, sy=None, pivot=(0, 0)):
        """파츠 변환. with c.xf(rot=20, pivot=어깨): 안에서 그린 것은 어깨를 축으로 돈다."""
        self._stack.append(self.M)
        self.M = self.M @ _mat(tx, ty, rot, sx, sy, pivot)
        try:
            yield
        finally:
            self.M = self._stack.pop()

    def camera(self, cx, cy, zoom=1.0, rot=0.0):
        """월드의 (cx,cy) 를 화면 중앙에 두고 zoom 배로 본다. 숏 맨 처음에 한 번 부른다."""
        m = _mat(self.w / 2 - cx, self.h / 2 - cy, rot, zoom, zoom, pivot=(cx, cy))
        self.M = m
        self._stack = []

    @property
    def zoom(self):
        return math.sqrt(abs(self.M[0, 0] * self.M[1, 1] - self.M[0, 1] * self.M[1, 0]))

    def to_screen(self, x, y):
        return (self.M[0, 0] * x + self.M[0, 1] * y + self.M[0, 2],
                self.M[1, 0] * x + self.M[1, 1] * y + self.M[1, 2])

    def layer(self):
        """같은 변환을 가진 빈 레이어. 잔상, 반투명 합성에 쓴다."""
        l = Canvas(self.w, self.h, self.ss)
        l.M = self.M.copy()
        l.rig = self.rig
        l.tags = self.tags
        l._tag = self._tag
        return l

    @contextmanager
    def part(self, name):
        """이 안에서 그린 픽셀에 부위 이름을 붙인다. '오른팔.upper', '오른팔.fore', '오른팔.hand' 처럼
        limb2 의 이름 뒤에 마디를 붙이면, QA 가 가려진 뒤 실제로 보이는 길이와 굵기를 잰다."""
        prev = self._tag
        self._tag = self.tags.setdefault(name, len(self.tags) + 1)
        try:
            yield
        finally:
            self._tag = prev

    def hold(self, name, ang):
        """limb2 로 그린 팔 name 이 쥔 물건의 축 방향(월드 각도, 도)을 기록한다.
        QA 가 물건과 아래팔 사이 각도를 본다(망치 쥐기는 60~110도)."""
        r = math.radians(ang)
        vx = self.M[0, 0] * math.cos(r) + self.M[0, 1] * math.sin(r)
        vy = self.M[1, 0] * math.cos(r) + self.M[1, 1] * math.sin(r)
        for e in reversed(self.rig):
            if e.get("name") == name:
                e["prop"] = round(math.degrees(math.atan2(vy, vx)), 1)
                break

    # --- 관절(인체 QA 용 기록) ---
    def limb2(self, name, root, tip, l1, l2, bend=1, kind="arm", body=None):
        """2관절 팔다리의 중간 관절(팔꿈치, 무릎)을 IK 로 구하고 QA 용으로 기록한다.
        (중간 관절, 실제 끝점) 을 돌려준다. 목표가 닿지 않으면 닿는 데까지만 뻗는다(팔을 늘이지 않는다).
        body 는 몸통 중심(가슴) 좌표. 주면 '팔꿈치가 몸 안쪽으로 꺾였는지' 를 QA 가 검사한다."""
        dx, dy = tip[0] - root[0], tip[1] - root[1]
        d = math.hypot(dx, dy)
        reach = d / max(1e-6, l1 + l2)
        if reach > 0.999:
            k = (l1 + l2) * 0.999 / max(d, 1e-6)
            tip = (root[0] + dx * k, root[1] + dy * k)
        mid = ik2(root, tip, l1, l2, bend)
        z = self.zoom
        self.rig.append({
            "name": name, "kind": kind, "reach": round(reach, 3),
            "pts": [[round(v, 2) for v in self.to_screen(*q)] for q in (root, mid, tip)],
            "len": [round(l1 * z, 2), round(l2 * z, 2)],
            "body": [round(v, 2) for v in self.to_screen(*body)] if body is not None else None,
        })
        return mid, tip

    def limb_mark(self, name, root, mid, tip, kind="arm", body=None):
        """IK 없이 직접 자리를 정한 팔다리(통째로 도는 팔, 어깨가 화면 밖인 팔)의 관절을 기록한다.
        limb2 와 똑같이 QA 대상이 된다. c.part(), c.hold() 도 같은 이름으로 쓴다."""
        z = self.zoom
        l1 = math.hypot(mid[0] - root[0], mid[1] - root[1])
        l2 = math.hypot(tip[0] - mid[0], tip[1] - mid[1])
        self.rig.append({
            "name": name, "kind": kind,
            "reach": round(math.hypot(tip[0] - root[0], tip[1] - root[1]) / max(1e-6, l1 + l2), 3),
            "pts": [[round(v, 2) for v in self.to_screen(*q)] for q in (root, mid, tip)],
            "len": [round(l1 * z, 2), round(l2 * z, 2)],
            "body": [round(v, 2) for v in self.to_screen(*body)] if body is not None else None,
        })

    def head_mark(self, top, chin, name="head"):
        """머리 꼭대기와 턱 끝을 기록한다(팔 길이 대 머리 비례 검사용)."""
        self.rig.append({"name": name, "kind": "head",
                         "pts": [[round(v, 2) for v in self.to_screen(*q)] for q in (top, chin)]})

    # --- 래스터 ---
    def mask(self, path, thr=0.5):
        """경로(다각형 하나 또는 여러 개) -> bool 마스크. 4배로 그려 과반 픽셀만 남긴다."""
        if isinstance(path, np.ndarray) and path.dtype == bool:
            return path
        polys = [path] if (isinstance(path, np.ndarray) and path.ndim == 2) else list(path)
        if polys and not isinstance(polys[0], np.ndarray) and np.asarray(polys[0]).ndim == 1:
            polys = [np.asarray(path, float)]
        m = np.zeros((self.h, self.w), bool)
        ss, M = self.ss, self.M
        for p in polys:
            p = np.asarray(p, float)
            if len(p) < 3:
                continue
            x = M[0, 0] * p[:, 0] + M[0, 1] * p[:, 1] + M[0, 2]
            y = M[1, 0] * p[:, 0] + M[1, 1] * p[:, 1] + M[1, 2]
            x0, x1 = max(0, int(math.floor(x.min())) - 1), min(self.w, int(math.ceil(x.max())) + 1)
            y0, y1 = max(0, int(math.floor(y.min())) - 1), min(self.h, int(math.ceil(y.max())) + 1)
            if x1 <= x0 or y1 <= y0:
                continue
            img = Image.new("L", ((x1 - x0) * ss, (y1 - y0) * ss), 0)
            ImageDraw.Draw(img).polygon(
                [((a - x0) * ss, (b - y0) * ss) for a, b in zip(x, y)], fill=255)
            small = np.asarray(img.reduce(ss)) if ss > 1 else np.asarray(img)
            m[y0:y1, x0:x1] |= small >= thr * 255
        return m

    def _paint(self, m, c, alpha=1.0, mode="normal"):
        if not m.any():
            return
        cc = col(c)
        if mode == "add":
            self.rgb[m] = np.minimum(255, self.rgb[m] + cc * alpha)
        elif alpha >= 1:
            self.rgb[m] = cc
        else:
            self.rgb[m] = self.rgb[m] * (1 - alpha) + cc * alpha
        self.a[m] = np.maximum(self.a[m], alpha if mode != "add" else self.a[m])
        if mode != "add" and alpha >= 0.5:
            self.ids[m] = self._tag

    def fill(self, path, c, clip=None, alpha=1.0, mode="normal", thr=0.5):
        """경로나 마스크를 색으로 칠하고 마스크를 돌려준다. clip 을 주면 그 안쪽만."""
        m = self.mask(path, thr)
        if clip is not None:
            m = m & clip
        self._paint(m, c, alpha, mode)
        return m

    def line(self, pts, c, width=1, clip=None, alpha=1.0):
        """1x 격자에 바로 긋는 선(속눈썹, 주름, 실, 반사선). 지터 없이 또렷하다."""
        img = Image.new("L", (self.w, self.h), 0)
        q = [self.to_screen(x, y) for x, y in pts]
        width = max(1, int(round(width * max(1.0, self.zoom * 0.75))))  # 클로즈업에서는 선도 굵어진다
        ImageDraw.Draw(img).line([(round(x), round(y)) for x, y in q], fill=255, width=width)
        m = np.asarray(img) > 0
        if clip is not None:
            m = m & clip
        self._paint(m, c, alpha)
        return m

    def dot(self, x, y, c, size=1, clip=None, alpha=1.0, mode="normal"):
        sx, sy = self.to_screen(x, y)
        x0, y0 = int(round(sx - size / 2)), int(round(sy - size / 2))
        m = np.zeros((self.h, self.w), bool)
        m[max(0, y0):max(0, y0 + size), max(0, x0):max(0, x0 + size)] = True
        if clip is not None:
            m = m & clip
        self._paint(m, c, alpha, mode)
        return m

    # --- 마스크 연산(셀 셰이딩) ---
    @staticmethod
    def shift(m, dx, dy):
        out = np.zeros_like(m)
        h, w = m.shape
        dx, dy = int(round(dx)), int(round(dy))
        xs0, xs1 = max(0, -dx), min(w, w - dx)
        ys0, ys1 = max(0, -dy), min(h, h - dy)
        if xs1 > xs0 and ys1 > ys0:
            out[ys0 + dy:ys1 + dy, xs0 + dx:xs1 + dx] = m[ys0:ys1, xs0:xs1]
        return out

    def edge(self, m, dx, dy):
        """마스크 m 에서 (dx,dy) 방향 가장자리 띠. 두께는 대략 |(dx,dy)|."""
        return m & ~self.shift(m, -dx, -dy)

    def shade(self, m, dx, dy, c, clip=None, alpha=1.0, mode="normal"):
        """가장자리 띠를 칠한다. 빛 반대쪽이면 그림자, 빛 쪽이면 림라이트."""
        e = self.edge(m, dx, dy)
        if clip is not None:
            e = e & clip
        self._paint(e, c, alpha, mode)
        return e

    @staticmethod
    def grow(m, r=1):
        img = Image.fromarray((m * 255).astype(np.uint8))
        return np.asarray(img.filter(ImageFilter.MaxFilter(2 * r + 1))) > 0

    def outline(self, m, c, r=1, alpha=1.0):
        """바깥 외곽선. 기본 화풍은 외곽선이 없지만, 배경과 붙는 곳에만 골라 쓴다."""
        o = self.grow(m, r) & ~m
        self._paint(o, c, alpha)
        return o

    # --- 그라디언트, 빛 ---
    def radial(self, cx, cy, rx, ry=None, screen=False):
        """중심 1 -> 반지름에서 0 인 필드."""
        ry = rx if ry is None else ry
        if not screen:
            cx, cy = self.to_screen(cx, cy)
            rx, ry = rx * self.zoom, ry * self.zoom
        yy, xx = np.mgrid[0:self.h, 0:self.w].astype(np.float32)
        d = np.sqrt(((xx - cx) / max(rx, 1e-3)) ** 2 + ((yy - cy) / max(ry, 1e-3)) ** 2)
        return np.clip(1 - d, 0, 1)

    def linear(self, x0, y0, x1, y1, screen=False):
        """(x0,y0) 에서 0, (x1,y1) 에서 1 인 필드."""
        if not screen:
            x0, y0 = self.to_screen(x0, y0)
            x1, y1 = self.to_screen(x1, y1)
        yy, xx = np.mgrid[0:self.h, 0:self.w].astype(np.float32)
        dx, dy = x1 - x0, y1 - y0
        return np.clip(((xx - x0) * dx + (yy - y0) * dy) / max(dx * dx + dy * dy, 1e-6), 0, 1)

    def ramp(self, field, cols, dither=0.5, clip=None, alpha=1.0):
        """0..1 필드를 색 계단으로 칠한다. 경계는 4x4 베이어 디더로 섞는다(0 이면 딱 끊김)."""
        n = len(cols)
        v = np.clip(field, 0, 1) * (n - 1)
        i = np.floor(v)
        fr = v - i
        if dither > 0:
            by = np.tile(_BAYER, (self.h // 4 + 1, self.w // 4 + 1))[:self.h, :self.w]
            up = ((fr - 0.5) / dither + 0.5) > by
        else:
            up = fr >= 0.5
        idx = np.clip(i + up, 0, n - 1).astype(int)
        pal = np.stack([col(c) for c in cols])
        img = pal[idx]
        m = np.ones((self.h, self.w), bool) if clip is None else clip
        if alpha >= 1:
            self.rgb[m] = img[m]
        else:
            self.rgb[m] = self.rgb[m] * (1 - alpha) + img[m] * alpha
        self.a[m] = 1
        return m

    def _steps(self, field, steps, dither):
        """0..1 필드를 steps 단계로 끊는다. dither>0 이면 단계 사이를 베이어 무늬로 섞는다."""
        v = np.clip(field, 0, 1) * steps
        if dither > 0:
            by = np.tile(_BAYER, (self.h // 4 + 1, self.w // 4 + 1))[:self.h, :self.w]
            fr = v - np.floor(v)
            q = (np.floor(v) + (((fr - 0.5) / dither + 0.5) > by)) / steps
        else:
            q = np.round(v) / steps
        return np.clip(q, 0, 1)

    def light(self, field, c, strength=1.0, steps=5, clip=None, dither=0.7):
        """가산 조명. 필드를 steps 단계로 끊고 경계를 디더로 섞어 더한다(띠가 지지 않는 픽셀 빛)."""
        q = self._steps(field, steps, dither)
        if clip is not None:
            q = q * clip
        self.rgb[:] = np.minimum(255, self.rgb + q[..., None] * col(c) * strength)

    def dark(self, field, c="#000000", strength=1.0, steps=5, clip=None, dither=0.7):
        """곱셈 어둠(비네트, 그림자 덩어리). field 가 1 인 곳이 가장 어둡다."""
        q = np.clip(self._steps(field, steps, dither) * strength, 0, 1)
        if clip is not None:
            q = q * clip
        self.rgb[:] = self.rgb * (1 - q[..., None]) + col(c) * q[..., None]

    def glow(self, m, c, r=4, strength=0.8, steps=3):
        """마스크 주변으로 번지는 띠 모양 광채(불, 달궈진 쇠, 반짝임)."""
        img = Image.fromarray((m * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(r))
        f = np.asarray(img, np.float32) / 255
        f = np.clip(f * 2.2, 0, 1)
        self.light(f, c, strength, steps, dither=0.5)

    # --- 화면 효과 ---
    def flash(self, c="#ffffff", alpha=1.0):
        self.rgb[:] = self.rgb * (1 - alpha) + col(c) * alpha

    def impact(self, dark="#000000", lightc="#ffffff", thr=110):
        """임팩트 프레임: 밝기를 두 색으로만 가른다. 타격 순간 1프레임."""
        lum = self.rgb @ np.array([0.299, 0.587, 0.114], np.float32)
        m = lum >= thr
        self.rgb[m] = col(lightc)
        self.rgb[~m] = col(dark)

    def tint(self, c, alpha=0.3, clip=None):
        m = np.ones((self.h, self.w), bool) if clip is None else clip
        self.rgb[m] = self.rgb[m] * (1 - alpha) + col(c) * alpha

    def comp(self, layer, alpha=1.0, dx=0, dy=0, mode="normal", outline=None, flat=None):
        """레이어를 위에 얹는다. alpha<1 이면 잔상. outline=색 이면 실루엣 바깥에 1px 테두리,
        flat=색 이면 레이어를 그 색 실루엣으로 바꿔 얹는다(잔상, 임팩트용)."""
        la, lrgb = layer.a, layer.rgb
        if flat is not None:
            lrgb = np.broadcast_to(col(flat), lrgb.shape)
        if outline is not None:
            sil = la > 0.5
            self._paint(self.shift(self.grow(sil, 1) & ~sil, dx, dy), outline, alpha)
        lid = layer.ids
        if dx or dy:
            la = np.roll(la, (dy, dx), (0, 1))
            lrgb = np.roll(lrgb, (dy, dx), (0, 1))
            lid = np.roll(lid, (dy, dx), (0, 1))
        if mode != "add":
            top = la * alpha >= 0.5
            self.ids[top] = lid[top] if flat is None else 0
        k = (la * alpha)[..., None]
        if mode == "add":
            self.rgb[:] = np.minimum(255, self.rgb + lrgb * k)
        else:
            self.rgb[:] = self.rgb * (1 - k) + lrgb * k
        self.a[:] = np.maximum(self.a, la * alpha)

    def speedlines(self, cx, cy, n=40, seed=1, c="#ffffff", r0=60, r1=400, width=(0.6, 3.0),
                   jitter=0.4, alpha=1.0, clip=None):
        """집중선. seed 를 프레임마다 바꾸면 떨리고, on(f,2) 로 묶으면 2프레임씩 유지된다."""
        polys = []
        for i in range(n):
            a = (i + rnd(seed, i, 1) * 0.8) * 360 / n
            w = width[0] + (width[1] - width[0]) * rnd(seed, i, 2)
            rr0 = r0 * (1 + jitter * (rnd(seed, i, 3) - 0.5) * 2)
            ar = math.radians(a)
            tip = (cx + math.cos(ar) * rr0, cy + math.sin(ar) * rr0)
            a0, a1 = math.radians(a - w / 2), math.radians(a + w / 2)
            polys.append(np.array([tip, (cx + math.cos(a0) * r1, cy + math.sin(a0) * r1),
                                   (cx + math.cos(a1) * r1, cy + math.sin(a1) * r1)]))
        return self.fill(polys, c, clip=clip, alpha=alpha)

    def rays(self, cx, cy, n=12, phase=0.0, c="#ffffff", r0=0, r1=400, duty=0.5, alpha=1.0,
             clip=None, mode="normal"):
        """회전하는 빛줄기 배경(완성, 등장 숏)."""
        step = 360 / n
        polys = [wedge(cx, cy, phase + i * step, phase + i * step + step * duty, r0, r1, n=4)
                 for i in range(n)]
        return self.fill(polys, c, clip=clip, alpha=alpha, mode=mode)

    def iris(self, cx, cy, r, c="#000000"):
        """원 밖을 칠한다(아이리스 전환). 화면 좌표."""
        yy, xx = np.mgrid[0:self.h, 0:self.w]
        m = (xx - cx) ** 2 + (yy - cy) ** 2 > r * r
        self.rgb[m] = col(c)

    # --- 미리 만든 픽셀 그림 얹기 ---
    def stamp(self, img, x, y, anchor="mm", flip=False, alpha=1.0, k=1):
        """이미 1x 픽셀로 된 그림(PNG 경로나 PIL 이미지)을 월드 좌표 (x,y) 에 얹는다.
        회전·소수 배율 없이 정수 위치, 정수 배율 k 로만 놓는다(픽셀 크기가 섞이지 않게).
        이미지 모델로 만든 큰 도트 일러스트나 pixel-director 로 맞춘 스프라이트를 쓸 때."""
        if isinstance(img, str):
            img = Image.open(img)
        img = img.convert("RGBA")
        if flip:
            img = img.transpose(Image.FLIP_LEFT_RIGHT)
        if k > 1:
            img = img.resize((img.width * k, img.height * k), Image.NEAREST)
        arr = np.asarray(img, np.float32)
        ih, iw = arr.shape[:2]
        sx, sy = self.to_screen(x, y)
        x0 = int(round(sx - {"l": 0, "m": iw / 2, "r": iw}[anchor[0]]))
        y0 = int(round(sy - {"t": 0, "m": ih / 2, "b": ih}[anchor[1]]))
        xs0, ys0, xs1, ys1 = max(0, x0), max(0, y0), min(self.w, x0 + iw), min(self.h, y0 + ih)
        if xs1 <= xs0 or ys1 <= ys0:
            return np.zeros((self.h, self.w), bool)
        src = arr[ys0 - y0:ys1 - y0, xs0 - x0:xs1 - x0]
        a = (src[..., 3:4] >= 128) * alpha  # 반투명 가장자리는 버린다
        self.rgb[ys0:ys1, xs0:xs1] = self.rgb[ys0:ys1, xs0:xs1] * (1 - a) + src[..., :3] * a
        m = np.zeros((self.h, self.w), bool)
        m[ys0:ys1, xs0:xs1] = a[..., 0] > 0
        self.a[m] = np.maximum(self.a[m], alpha)
        return m

    # --- 글자 ---
    def text(self, s, x, y, size=16, c="#ffffff", font=None, anchor="mm", outline=None,
             shadow=None, scale=1, clip=None):
        """1비트(안티에일리어싱 없음) 글자. 화면 좌표, anchor 는 Pillow 규칙(mm=가운데)."""
        m = text_mask(s, size, font, scale)
        th, tw = m.shape
        ax = {"l": 0, "m": tw / 2, "r": tw}[anchor[0]]
        ay = {"t": 0, "m": th / 2, "b": th}[anchor[1]]
        x0, y0 = int(round(x - ax)), int(round(y - ay))
        full = np.zeros((self.h, self.w), bool)
        xs0, ys0 = max(0, x0), max(0, y0)
        xs1, ys1 = min(self.w, x0 + tw), min(self.h, y0 + th)
        if xs1 > xs0 and ys1 > ys0:
            full[ys0:ys1, xs0:xs1] = m[ys0 - y0:ys1 - y0, xs0 - x0:xs1 - x0]
        if clip is not None:
            full &= clip
        if shadow:
            self._paint(self.shift(self.grow(full, 1) if outline else full, shadow[1], shadow[2]),
                        shadow[0])
        if outline:
            self._paint(self.grow(full, 1), outline)
        self._paint(full, c)
        return full

    # --- 출력 ---
    def image(self):
        img = np.clip(self.rgb, 0, 255).astype(np.uint8)
        dx, dy = self.shake
        if dx or dy:  # 가장자리 픽셀을 늘려 채운다(흔들릴 때 검은 띠가 드러나지 않게)
            h, w = img.shape[:2]
            img = img[np.clip(np.arange(h) - dy, 0, h - 1)][:, np.clip(np.arange(w) - dx, 0, w - 1)]
        if self.bars:
            bc = col(self.bar_col).astype(np.uint8)
            img[:self.bars] = bc
            img[-self.bars:] = bc
        return Image.fromarray(img, "RGB")


_FONT_CACHE: dict = {}
FONT_FALLBACK = [
    os.path.expanduser("~/Library/Fonts/Galmuri11-Bold.ttf"),
    os.path.expanduser("~/Library/Fonts/Paperlogy-9Black.ttf"),
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
    "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
    "C:/Windows/Fonts/malgunbd.ttf",
]


def text_mask(s, size=16, font=None, scale=1):
    k = (font, size)
    if k not in _FONT_CACHE:
        f = None
        for p in ([font] if font else []) + FONT_FALLBACK:
            if p and os.path.exists(p):
                try:
                    f = ImageFont.truetype(p, size, index=6 if p.endswith(".ttc") else 0)
                except Exception:
                    f = ImageFont.truetype(p, size)
                break
        _FONT_CACHE[k] = f or ImageFont.load_default()
    f = _FONT_CACHE[k]
    l, t, r, b = f.getbbox(s)
    img = Image.new("1", (max(1, r - l + 2), max(1, b - t + 2)), 0)
    d = ImageDraw.Draw(img)
    d.fontmode = "1"
    d.text((1 - l, 1 - t), s, fill=1, font=f)
    m = np.asarray(img).astype(bool)
    if scale > 1:
        m = np.kron(m, np.ones((scale, scale), bool))
    return m


# ----------------------------------------------------------------------------
# 필름(숏 타임라인)
# ----------------------------------------------------------------------------
class Film:
    """숏을 순서대로 이어 붙인 컷신 한 편.

    film = Film(384, 216, fps=24)

    @film.shot("이름", frames=30)
    def s(c, f, u):   # c=Canvas, f=숏 안 프레임 번호, u=0..1 진행도
        ...
    film.render("out")
    """

    def __init__(self, w=384, h=216, fps=24, ss=4, bars=0, palette_lock=0):
        self.w, self.h, self.fps, self.ss = w, h, fps, ss
        self.bars = bars
        self.palette_lock = palette_lock
        self.shots = []

    def shot(self, name, frames, note=""):
        def deco(fn):
            self.shots.append({"name": name, "frames": frames, "draw": fn, "note": note})
            return fn
        return deco

    @property
    def total(self):
        return sum(s["frames"] for s in self.shots)

    def ranges(self):
        out, f0 = [], 0
        for s in self.shots:
            out.append((s, f0, f0 + s["frames"]))
            f0 += s["frames"]
        return out

    def frame(self, F):
        for s, f0, f1 in self.ranges():
            if f0 <= F < f1:
                c = Canvas(self.w, self.h, self.ss, bg="#000000")
                c.bars = self.bars
                f = F - f0
                s["draw"](c, f, f / max(1, s["frames"] - 1))
                _flesh(c)
                self.last_rig = c.rig
                return c.image()
        raise IndexError(F)

    def still(self, name, f, scale=3, path=None):
        """숏 이름과 프레임 번호로 한 장만 뽑는다(그림 다듬을 때)."""
        for s, f0, f1 in self.ranges():
            if s["name"] == name:
                img = self.frame(f0 + f)
                img = img.resize((self.w * scale, self.h * scale), Image.NEAREST)
                if path:
                    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
                    img.save(path)
                return img
        raise KeyError(name)

    def strip(self, name, frames, path, scale=2, cols=4):
        """한 숏의 여러 프레임을 한 장에 늘어놓는다(움직임 검수)."""
        ims = []
        for s, f0, f1 in self.ranges():
            if s["name"] == name:
                ims = [(f, self.frame(f0 + f)) for f in frames if f < s["frames"]]
        return _grid(ims, self.w, self.h, scale, cols, path)

    def render(self, out, scale=5, gif_scale=2, mp4=True, gif=True, webm=False, sheet_every=6,
               only=None, quiet=False):
        fdir = os.path.join(out, "frames")
        if os.path.isdir(fdir):
            shutil.rmtree(fdir)
        os.makedirs(fdir, exist_ok=True)
        frames, rigs = [], {}
        for s, f0, f1 in self.ranges():
            if only and s["name"] not in only:
                continue
            for F in range(f0, f1):
                frames.append((F, self.frame(F)))
                if self.last_rig:
                    rigs[len(frames) - 1] = self.last_rig
            if not quiet:
                print(f"  숏 {s['name']}: {s['frames']}프레임")
        if self.palette_lock:
            frames = _lock_palette(frames, self.palette_lock)
        for i, (F, im) in enumerate(frames):
            im.save(os.path.join(fdir, f"{i:04d}.png"))
        manifest = {
            "width": self.w, "height": self.h, "fps": self.fps, "frames": len(frames),
            "scale": scale,
            "shots": [{"name": s["name"], "start": f0, "end": f1, "seconds": round((f1 - f0) / self.fps, 3),
                       "note": s["note"]} for s, f0, f1 in self.ranges()
                      if not only or s["name"] in only],
        }
        with open(os.path.join(out, "timeline.json"), "w") as fp:
            json.dump(manifest, fp, ensure_ascii=False, indent=2)
        with open(os.path.join(out, "rig.json"), "w") as fp:
            json.dump({str(k): v for k, v in rigs.items()}, fp)
        if sheet_every:
            _grid([(F, im) for i, (F, im) in enumerate(frames) if i % sheet_every == 0],
                  self.w, self.h, 1, 6, os.path.join(out, "sheet.png"))
        # 제3자 검수용: 숏마다 세 장(초반, 중반, 후반)을 3배로
        rdir = os.path.join(out, "review")
        if os.path.isdir(rdir):
            shutil.rmtree(rdir)
        os.makedirs(rdir, exist_ok=True)
        idx = {F: i for i, (F, _) in enumerate(frames)}
        for n, (s, f0, f1) in enumerate(self.ranges()):
            for tag, u in (("a", 0.2), ("b", 0.55), ("c", 0.9)):
                F = f0 + int((f1 - f0 - 1) * u)
                if F in idx:
                    im = frames[idx[F]][1]
                    im.resize((self.w * 3, self.h * 3), Image.NEAREST).save(
                        os.path.join(rdir, f"{n + 1}_{s['name']}_{tag}.png"))
            F = f0 + int((f1 - f0 - 1) * 0.55)   # 팔다리 확대: 얼굴에 눈이 가서 팔을 놓치지 않게 따로 보여 준다
            if F in idx and idx[F] in rigs:
                im = frames[idx[F]][1]
                for e in rigs[idx[F]]:
                    if e.get("kind") == "head":
                        continue
                    xs = [q[0] for q in e["pts"]]
                    ys = [q[1] for q in e["pts"]]
                    box = (max(0, int(min(xs)) - 30), max(0, int(min(ys)) - 30),
                           min(self.w, int(max(xs)) + 30), min(self.h, int(max(ys)) + 30))
                    if box[2] - box[0] > 24 and box[3] - box[1] > 24:
                        cr = im.crop(box)
                        cr.resize((cr.width * 6, cr.height * 6), Image.NEAREST).save(
                            os.path.join(rdir, f"{n + 1}_{s['name']}_확대_{e['name']}.png"))
        if rigs:  # 뼈대 겹쳐 보기: 관절이 기록된 프레임만, 문제 관절은 빨강
            pick = sorted(rigs)[::max(1, len(rigs) // 12)][:12]
            _grid([(frames[i][0], _bones(frames[i][1], rigs[i], 3)) for i in pick],
                  self.w * 3, self.h * 3, 1, 3, os.path.join(out, "bones.png"))
        ff = shutil.which("ffmpeg")
        if ff and frames:
            src = ["-framerate", str(self.fps), "-i", os.path.join(fdir, "%04d.png")]
            q = ["-hide_banner", "-loglevel", "error", "-y"]
            if mp4:
                subprocess.run([ff, *q, *src, "-vf", f"scale=iw*{scale}:ih*{scale}:flags=neighbor",
                                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "17",
                                "-preset", "slow", "-movflags", "+faststart",
                                os.path.join(out, "cutscene.mp4")], check=True)
            if webm:
                subprocess.run([ff, *q, *src, "-vf", f"scale=iw*{scale}:ih*{scale}:flags=neighbor",
                                "-c:v", "libvpx-vp9", "-crf", "18", "-b:v", "0",
                                os.path.join(out, "cutscene.webm")], check=True)
            if gif:
                subprocess.run([ff, *q, *src, "-vf",
                                f"scale=iw*{gif_scale}:ih*{gif_scale}:flags=neighbor,split[a][b];"
                                "[a]palettegen=max_colors=128:stats_mode=diff[p];"
                                "[b][p]paletteuse=dither=none",
                                os.path.join(out, "cutscene.gif")], check=True)
        if not quiet:
            print(f"완료: {len(frames)}프레임, {len(frames) / self.fps:.2f}초 -> {out}")
        return manifest


def _grid(ims, w, h, scale, cols, path):
    if not ims:
        return None
    rows = (len(ims) + cols - 1) // cols
    W, H = w * scale, h * scale
    sheet = Image.new("RGB", (cols * (W + 2), rows * (H + 12)), (24, 24, 24))
    d = ImageDraw.Draw(sheet)
    for i, (F, im) in enumerate(ims):
        x, y = (i % cols) * (W + 2), (i // cols) * (H + 12)
        sheet.paste(im.resize((W, H), Image.NEAREST), (x, y + 11))
        d.text((x + 2, y), str(F), fill=(255, 220, 0))
    if path:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        sheet.save(path)
    return sheet


def _lock_palette(frames, n):
    """모든 프레임에서 공통 팔레트 n 색을 뽑아 전 프레임을 그 색으로 고정(색 떨림 방지)."""
    ims = [im for _, im in frames]
    w, h = ims[0].size
    step = max(1, len(ims) // 48)
    sample = ims[::step]
    mosaic = Image.new("RGB", (w * len(sample), h))
    for i, im in enumerate(sample):
        mosaic.paste(im, (i * w, 0))
    pal = mosaic.quantize(colors=n, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    return [(F, im.quantize(palette=pal, dither=Image.Dither.NONE).convert("RGB")) for F, im in frames]


# ----------------------------------------------------------------------------
# 검수(QA): 렌더한 폴더를 숫자로 읽는다
# ----------------------------------------------------------------------------
def _cross(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _flesh(c):
    """부위 태그(c.part)가 붙은 팔다리마다, 다 그린 뒤 실제로 보이는 픽셀로 길이와 굵기를 잰다."""
    H, W = c.ids.shape
    for e in c.rig:
        if e.get("kind") == "head":
            continue
        r, m, t = e["pts"]
        if not all(0 <= q[0] < W and c.bars <= q[1] < H - c.bars for q in (m, t)):
            continue  # 팔꿈치나 손이 화면 밖이면 재지 않는다

        def seg(tag, o, q, also=()):
            tids = [c.tags.get(f"{e['name']}.{t_}") for t_ in (tag,) + tuple(also)]
            tids = [t_ for t_ in tids if t_]
            if not tids:
                return None
            ys, xs = np.nonzero(np.isin(c.ids, tids))
            L = math.hypot(q[0] - o[0], q[1] - o[1]) or 1.0
            ux, uy = (q[0] - o[0]) / L, (q[1] - o[1]) / L
            return ((xs - o[0]) * ux + (ys - o[1]) * uy, -(xs - o[0]) * uy + (ys - o[1]) * ux, L)

        def width(sd, a, b):
            s_, d_, L = sd
            k = (s_ >= a * L) & (s_ <= b * L)
            return float(d_[k].max() - d_[k].min() + 1) if k.sum() >= 3 else 0.0

        out = {}
        up, fo, hd = seg("upper", r, m, also=("sleeve",)), seg("fore", m, t), seg("hand", m, t)
        sl = seg("sleeve", r, m)
        root_on = 0 <= r[0] < W and c.bars <= r[1] < H - c.bars
        if sl is not None and root_on and len(sl[0]) >= 3:
            out["sleeve_cover"] = max(0.0, float(sl[0].max())) / sl[2]  # 옷이 위팔을 어디까지 덮었나
        if up is not None:
            k = (up[0] >= 0) & (up[0] <= up[2])
            if 0 <= r[0] < W and c.bars <= r[1] < H - c.bars:  # 어깨가 화면 밖이면 잘린 길이라 재지 않는다
                out["vis_upper"] = float(up[0][k].max() - up[0][k].min() + 1) if k.sum() >= 3 else 0.0
            out["w_upper_end"] = width(up, 0.72, 0.97)
            if root_on:
                out["w_upper_start"] = width(up, 0.05, 0.3)
        if fo is not None:
            k = (fo[0] >= 0) & (fo[0] <= fo[2])
            out["vis_fore"] = float(fo[0][k].max() - fo[0][k].min() + 1) if k.sum() >= 3 else 0.0
            out["fore_frac"] = out["vis_fore"] / fo[2]
            out["w_fore_start"] = width(fo, 0.06, 0.3)
            out["w_fore_end"] = width(fo, 0.62, 0.88)  # 손목 쪽(장갑 깃 포함)
        if hd is not None and len(hd[1]) >= 3:
            out["w_hand"] = float(hd[1].max() - hd[1].min() + 1)
        if out:
            e["flesh"] = {k: round(v, 2) for k, v in out.items()}


def limb_issues(e):
    """관절 기록 하나를 보고 인체상 어색한 점을 찾는다. [(코드, 설명)]
    뼈대(관절 위치)와 살(가려진 뒤 보이는 길이, 굵기, 쥔 물건의 각도)을 모두 본다."""
    out = []
    if e.get("kind") == "head":
        return out
    r, m, t = e["pts"]
    total = e["len"][0] + e["len"][1]
    span = math.hypot(t[0] - r[0], t[1] - r[1])
    dev = abs(_cross(r, t, m)) / max(span, 1e-6) / max(total, 1e-6)  # 관절이 직선에서 벗어난 정도
    if e["reach"] > 1.0:
        out.append(("reach", f"손(발)이 닿지 않는 곳을 가리킨다(팔 길이의 {e['reach'] * 100:.0f}%). "
                             "팔을 늘이지 말고 어깨나 몸을 그쪽으로 옮겨라"))
    if e.get("body") and dev > 0.1 and e["kind"] == "arm":
        # 팔꿈치가 어깨-손 직선에서 벗어난 방향. 정면 캐릭터의 팔꿈치는 바깥이나 아래를 향한다.
        k = ((m[0] - r[0]) * (t[0] - r[0]) + (m[1] - r[1]) * (t[1] - r[1])) / max(span * span, 1e-6)
        vx, vy = m[0] - (r[0] + (t[0] - r[0]) * k), m[1] - (r[1] + (t[1] - r[1]) * k)
        outward = 1 if r[0] >= e["body"][0] else -1
        if vx * outward < 0 and vy < 0:
            out.append(("inward", "팔꿈치가 몸 안쪽 위(머리, 목 쪽)로 꺾였다. bend 부호를 바꿔 바깥이나 아래로 꺾어라"))
    a1 = math.atan2(r[1] - m[1], r[0] - m[0])
    a2 = math.atan2(t[1] - m[1], t[0] - m[0])
    ang = abs((math.degrees(a1 - a2) + 180) % 360 - 180)
    if ang < 35:
        out.append(("fold", f"관절이 {ang:.0f}도로 접혔다. 35도보다 좁으면 팔이 겹쳐 뭉개진다"))
    for i, (p, q) in enumerate(((r, m), (m, t))):
        ln = math.hypot(q[0] - p[0], q[1] - p[1])
        if abs(ln - e["len"][i]) / max(e["len"][i], 1e-6) > 0.12:
            out.append(("stretch", f"뼈 길이가 정해진 값과 {abs(ln - e['len'][i]) / e['len'][i] * 100:.0f}% 다르다(고무 팔)"))
    # ---- 살 검사: 뼈대가 맞아도 그림이 틀릴 수 있다 ----
    fl = e.get("flesh") or {}
    g = fl.get
    if g("fore_frac") is not None and g("fore_frac") < 0.6:
        out.append(("hidden", f"아래팔이 뼈 길이의 {g('fore_frac') * 100:.0f}%만 보인다(손, 소품, 옷에 가렸다). "
                              "60% 이상 드러나야 위팔과 아래팔 두 마디로 읽힌다"))
    if g("vis_upper") and g("vis_fore"):
        q = g("vis_upper") / g("vis_fore")
        if q > 1.5 or q < 0.67:
            out.append(("ratio", f"보이는 위팔이 보이는 아래팔의 {q:.1f}배. 0.67~1.5배를 벗어나면 한쪽 마디가 짧아 보인다"))
    if g("w_upper_end") and g("w_fore_start") and g("w_upper_end") / g("w_fore_start") > 1.25:
        out.append(("step", f"팔꿈치에서 굵기가 {g('w_upper_end'):.0f}px 에서 {g('w_fore_start'):.0f}px 로 뚝 끊긴다. "
                            "소매나 옷이 팔꿈치를 덮어 아래팔이 원통 끝에서 솟아 보인다. 옷을 위팔 중간에서 끊어 맨 팔꿈치를 드러내라"))
    if g("w_fore_start") and g("w_fore_end") and g("w_fore_end") > g("w_fore_start") * 1.2:
        out.append(("taper", f"아래팔이 손목 쪽으로 굵어진다({g('w_fore_start'):.0f}px -> {g('w_fore_end'):.0f}px). 팔꿈치 쪽이 굵어야 한다"))
    if g("w_hand") and g("w_fore_end") and g("w_hand") / g("w_fore_end") > 1.6:
        out.append(("ball", f"주먹({g('w_hand'):.0f}px)이 손목 쪽 아래팔({g('w_fore_end'):.0f}px)의 {g('w_hand') / g('w_fore_end'):.1f}배. "
                            "막대 위에 얹힌 공처럼 보인다. 손목 깃을 넓히거나 손을 줄여 1.6배 안으로 이어라"))
    if g("sleeve_cover") is not None and g("sleeve_cover") > 0.7:
        out.append(("covered", f"옷(소매)이 위팔의 {g('sleeve_cover') * 100:.0f}%를 덮는다. 70%를 넘으면 맨 위팔이 묻혀 "
                               "아래팔이 어깨에서 바로 솟아 보인다. 옷을 위팔 절반에서 끊고, 끝은 둥글리지 말고 평평하게 잘라라"))
    if g("w_upper_start") and g("w_upper_end") and g("w_upper_start") / g("w_upper_end") > 1.4:
        out.append(("puff", f"어깨 쪽 굵기({g('w_upper_start'):.0f}px)가 팔꿈치 쪽({g('w_upper_end'):.0f}px)의 "
                            f"{g('w_upper_start') / g('w_upper_end'):.1f}배. 소매가 공처럼 부풀어 위팔이 관으로 읽히지 않는다"))
    if g("w_upper_end") and e["len"][0] / g("w_upper_end") < 1.8:
        out.append(("stub", f"위팔이 길이 {e['len'][0]:.0f}px 에 굵기 {g('w_upper_end'):.0f}px({e['len'][0] / g('w_upper_end'):.1f}배). "
                            "1.8배보다 짧으면 토막으로 보인다. 뼈를 늘이거나 굵기를 줄여라"))
    if g("w_fore_start") and e["len"][1] / g("w_fore_start") < 2.1:
        out.append(("stub", f"아래팔이 길이 {e['len'][1]:.0f}px 에 굵기 {g('w_fore_start'):.0f}px({e['len'][1] / g('w_fore_start'):.1f}배). "
                            "2.1배보다 짧으면 토막으로 보인다. 뼈를 늘이거나 굵기를 줄여라"))
    if g("w_hand") and g("w_hand") / e["len"][1] > 0.62:
        out.append(("bigfist", f"주먹 폭({g('w_hand'):.0f}px)이 아래팔 길이({e['len'][1]:.0f}px)의 {g('w_hand') / e['len'][1] * 100:.0f}%. "
                               "62%를 넘으면 주먹이 팔보다 커 보인다. 팔을 늘이거나 손을 줄여라"))
    if e.get("prop") is not None:
        fa = math.degrees(math.atan2(t[1] - m[1], t[0] - m[0]))
        d = abs((e["prop"] - fa + 90) % 180 - 90)  # 0..90
        if d < 50:
            out.append(("grip", f"쥔 물건과 아래팔 사이가 {d:.0f}도. 망치 쥐듯 쥔 손은 60~110도가 편하고 50도가 손목의 한계다. "
                                "지금은 자루 끝이 손목을 파고든다. 아래팔 방향이나 물건 각도를 바꿔라"))
    ua = math.degrees(math.atan2(m[1] - r[1], m[0] - r[0]))
    fa = math.degrees(math.atan2(t[1] - m[1], t[0] - m[0]))
    horiz = min(abs(ua) % 180, 180 - abs(ua) % 180)
    vert = abs(abs(fa) % 180 - 90)
    if e["kind"] == "arm" and horiz < 25 and vert < 15 and 75 < ang < 130:
        out.append(("L", f"위팔이 수평에서 {horiz:.0f}도, 아래팔이 수직에서 {vert:.0f}도. 기계적인 ㄴ자로 보인다. "
                         "두 마디를 10~20도씩 기울여라"))
    return out


def _bones(im, rig, k=3):
    im = im.resize((im.width * k, im.height * k), Image.NEAREST).convert("RGB")
    d = ImageDraw.Draw(im)
    for e in rig:
        bad = bool(limb_issues(e))
        pts = [(x * k, y * k) for x, y in e["pts"]]
        c = (255, 40, 60) if bad else ((80, 255, 160) if e.get("kind") != "head" else (120, 200, 255))
        d.line(pts, fill=(0, 0, 0), width=5)
        d.line(pts, fill=c, width=3)
        for x, y in pts:
            d.ellipse((x - 4, y - 4, x + 4, y + 4), fill=c, outline=(0, 0, 0))
        d.text((pts[0][0] + 6, pts[0][1] - 12), e["name"] + (" !" if bad else ""), fill=c)
    return im


def _runs(nums):
    nums = sorted(nums)
    out, a = [], None
    for i, n in enumerate(nums):
        if a is None:
            a = n
        if i + 1 == len(nums) or nums[i + 1] != n + 1:
            out.append(f"{a}" if a == n else f"{a}~{n}")
            a = None
    return ", ".join(out)


def qa_rig(out, tl):
    """rig.json(관절 기록)으로 팔다리를 검사한다. 경고 문장 목록을 돌려준다."""
    path = os.path.join(out, "rig.json")
    if not os.path.exists(path):
        return ["관절 기록(rig.json)이 없다. 다시 렌더하라."]
    with open(path) as fp:
        rig = {int(k): v for k, v in json.load(fp).items()}
    if not rig:
        return ["관절 기록이 비어 있다. 캐릭터의 팔다리를 c.limb2() 로 그려야 인체 검사가 된다 "
                "(팔다리가 화면에 안 나오는 컷신이면 무시)."]
    base = tl["shots"][0]["start"] if tl["shots"] else 0
    warns = []
    for s in tl["shots"]:
        a, b = s["start"] - base, s["end"] - base
        found, flips, prev_side, lens, heads = {}, {}, {}, {}, []
        for i in range(a, b):
            for e in rig.get(i, []):
                if e["kind"] == "head":
                    heads.append(math.hypot(e["pts"][1][0] - e["pts"][0][0], e["pts"][1][1] - e["pts"][0][1]))
                    continue
                for code, msg in limb_issues(e):
                    rec = found.setdefault((e["name"], code), [msg, [], []])
                    rec[1].append(i - a)
                    rec[2].append(msg)
                r, m, t = e["pts"]
                total = e["len"][0] + e["len"][1]
                cr = _cross(r, t, m)
                if abs(cr) / max(math.hypot(t[0] - r[0], t[1] - r[1]), 1e-6) / total > 0.08:
                    side = cr > 0
                    if e["name"] in prev_side and prev_side[e["name"]] != side:
                        flips.setdefault(e["name"], []).append(i - a)
                    prev_side[e["name"]] = side
                if e["kind"] == "arm":
                    lens.setdefault(e["name"], []).append(total)
        level = []
        for i in range(a, b):
            arms_i = [e for e in rig.get(i, []) if e["kind"] == "arm"]
            hd_i = [e for e in rig.get(i, []) if e["kind"] == "head"]
            if len(arms_i) == 2 and hd_i:
                hh = math.hypot(hd_i[0]["pts"][1][0] - hd_i[0]["pts"][0][0], hd_i[0]["pts"][1][1] - hd_i[0]["pts"][0][1])
                up_ = [e for e in arms_i if e["pts"][0][1] - e["pts"][2][1] > 0.3 * (e["len"][0] + e["len"][1])]
                if len(up_) == 1 and abs(arms_i[0]["pts"][0][1] - arms_i[1]["pts"][0][1]) < 0.04 * hh:
                    level.append(i - a)
        if len(level) > 2:
            warns.append(f"숏 '{s['name']}': 한 팔을 어깨 위로 들었는데 양 어깨 높이가 같다. 든 쪽 어깨를 올리고 "
                         f"몸통을 기울여야 몸이 팔에 반응한다 (숏 안 프레임 {_runs(level)})")
        for (name, code), (msg, frs, msgs) in found.items():
            msg = msgs[len(msgs) // 2]  # 수치는 구간 가운데 프레임의 값
            warns.append(f"숏 '{s['name']}' {name}: {msg} (숏 안 프레임 {_runs(frs)})")
        for name, frs in flips.items():
            warns.append(f"숏 '{s['name']}' {name}: 관절 꺾임 방향이 프레임 사이에 뒤집힌다(팔꿈치가 튄다) (프레임 {_runs(frs)})")
        arms = {n: sum(v) / len(v) for n, v in lens.items()}
        if len(arms) >= 2:
            lo, hi = min(arms.values()), max(arms.values())
            if (hi - lo) / hi > 0.15:
                warns.append(f"숏 '{s['name']}': 팔 길이가 서로 {(hi - lo) / hi * 100:.0f}% 다르다 "
                             f"({', '.join(f'{n} {v:.0f}px' for n, v in arms.items())}). 원근이 아니라면 맞춰라")
        if heads and arms:
            hd = sum(heads) / len(heads)
            for n, v in arms.items():
                if not 1.0 <= v / hd <= 3.6:
                    warns.append(f"숏 '{s['name']}' {n}: 팔 길이가 머리 높이의 {v / hd:.1f}배. 1.0~3.6배를 벗어나면 비례가 어색하다")
    return warns


def qa(out):
    """python3 pxcut.py qa <out 폴더>. 숏별 길이, 색 수, 움직임, 홀드, 번쩍임을 표로 내고 경고한다."""
    with open(os.path.join(out, "timeline.json")) as fp:
        tl = json.load(fp)
    fdir = os.path.join(out, "frames")
    names = sorted(n for n in os.listdir(fdir) if n.endswith(".png"))
    fr = [np.asarray(Image.open(os.path.join(fdir, n)).convert("RGB"), np.int16) for n in names]
    warns, rows, base = [], [], tl["shots"][0]["start"] if tl["shots"] else 0
    for s in tl["shots"]:
        a, b = s["start"] - base, s["end"] - base
        seg = fr[a:b]
        if not seg:
            continue
        cols = max(len(np.unique(x.reshape(-1, 3), axis=0)) for x in seg[::3])
        diff = [float((np.abs(seg[i] - seg[i - 1]).sum(2) > 24).mean()) for i in range(1, len(seg))]
        lum = [float(x.mean()) for x in seg]
        hold = run = 0
        for d in diff:
            run = run + 1 if d < 0.002 else 0
            hold = max(hold, run)
        flashes = sum(1 for i in range(1, len(lum)) if lum[i] - lum[i - 1] > 60)
        rows.append((s["name"], s["seconds"], cols, sum(diff) / max(1, len(diff)), hold, flashes))
        if s["seconds"] < 0.4:
            warns.append(f"숏 '{s['name']}': {s['seconds']}초는 너무 짧아 읽히지 않는다(0.5초 이상).")
        if s["seconds"] > 3.2:
            warns.append(f"숏 '{s['name']}': {s['seconds']}초는 길다. 컷을 나누거나 카메라를 움직여라.")
        if hold > 14:
            warns.append(f"숏 '{s['name']}': {hold}프레임 동안 화면이 완전히 멈춘다. 머리카락, 불씨, 카메라 중 하나는 움직여라.")
        if cols > 160:
            warns.append(f"숏 '{s['name']}': 한 프레임에 {cols}색. 반투명 합성이 많다. Film(palette_lock=64) 를 켜라.")
        if flashes > 4:
            warns.append(f"숏 '{s['name']}': 번쩍임 {flashes}회. 1초에 3회를 넘기면 눈이 피로하다(광과민 주의).")
    print(f"{'숏':<8}{'초':>6}{'최대색':>8}{'움직임':>8}{'최장홀드':>8}{'번쩍임':>6}")
    for n, sec, cols, mv, hold, fl in rows:
        print(f"{n:<8}{sec:>6.2f}{cols:>8}{mv * 100:>7.1f}%{hold:>8}{fl:>6}")
    total = sum(r[1] for r in rows)
    print(f"전체 {total:.2f}초, {len(rows)}숏, 숏 평균 {total / max(1, len(rows)):.2f}초")
    rw = qa_rig(out, tl)
    print("-- 인체(관절) 검사 --")
    for w in rw:
        print("경고:", w)
    if not rw:
        print("관절 경고 없음.")
    print("-- 화면 검사 --")
    for w in warns:
        print("경고:", w)
    if not warns:
        print("화면 경고 없음.")
    print("숫자 검사는 여기까지. 이어서 bones.png(뼈대), sheet.png(흐름)를 열어 보고, "
          "references/qa.md 의 눈 검수와 제3자 검수를 한다.")
    return rw + warns


if __name__ == "__main__":
    import sys
    if len(sys.argv) >= 3 and sys.argv[1] == "qa":
        qa(sys.argv[2])
    else:
        print("사용법: python3 pxcut.py qa <렌더 폴더>")
