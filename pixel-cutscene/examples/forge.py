"""시험 컷신 "대장간 강화": pixel-cutscene 스킬의 pxcut 엔진으로 그린 오리지널 컷신.

실행:  python3 forge.py            # 전체 렌더 -> out/
       python3 forge.py still 완성 30   # 한 장만
"""
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
from pxcut import (Film, blob, burst, capsule, clamp, ease, ell, ik2, key, lerp, limb, mix,  # noqa: E402
                   on, quad, rect, rnd, shake, wedge)

HERE = os.path.dirname(os.path.abspath(__file__))

# ----------------------------------------------------------------------------
# 팔레트 (재질마다 하이라이트 / 기본 / 그림자 / 깊은 그림자, 그림자는 보라 쪽으로 휴 시프트)
# ----------------------------------------------------------------------------
SK = dict(hi="#f8cf9f", b="#e6a674", sh="#bd6f55", dp="#84414a")
HR = dict(hi="#ffb648", b="#ea742c", sh="#b6442e", dp="#712736")
AP = dict(hi="#62bcab", b="#308888", sh="#215c6e", dp="#193c54")
SHt = dict(hi="#fff4d8", b="#ead8b2", sh="#bca08e", dp="#806878")
GL = dict(hi="#b8704c", b="#83463a", sh="#5a2e32", dp="#3a202a")
BR = dict(hi="#ffe98f", b="#dcae3e", sh="#9a6c2f", dp="#5e3f2a")
ST = dict(hi="#f4f9fb", b="#bccad5", sh="#8091a6", dp="#4c5a73", dk="#2b3349")
HOT = ["#8c2024", "#da421d", "#ff8c2b", "#ffd45a", "#fff8c6"]
BG = ["#0c0a13", "#15111f", "#1f182c", "#2e2038", "#452a42"]
RED = dict(hi="#ff7058", b="#da423c", sh="#98283c")
LENS = "#18262f"
INK = "#1a1220"
WHITE = "#fff8e8"


def body3(c, m, pal, lx=-1, k=3, rim=True, deep=False):
    """재질 팔레트로 3톤 셀 셰이딩. lx=-1 이면 빛이 왼쪽 위."""
    c.shade(m, -lx * k, k * 0.7, pal["sh"])
    if deep:
        c.shade(m, -lx * 1.2, 1.2, pal["dp"])
    if rim:
        c.shade(m, lx * 1.3, -1.0, pal["hi"])


# ----------------------------------------------------------------------------
# 캐릭터: 단야 (대장장이). 원점 = 목 밑, y 는 아래로 +.
# ----------------------------------------------------------------------------
def ponytail(c, sway=0.0, lx=-1, side=-1, lift=0.0):
    """포니테일. side=-1 이면 화면 왼쪽으로 날린다. lift 가 크면 바람에 들린다."""
    s, d, L = sway, side, lift
    P = lambda x, y: (d * x, y)
    tail = blob([P(8, -52), P(22, -61), P(40, -60 + s - L * 4), P(56, -50 + s * 3 - L * 10),
                 P(68, -34 + s * 5 - L * 16), P(74, -14 + s * 8 - L * 22), P(70, -2 + s * 9 - L * 24),
                 P(64, -14 + s * 7 - L * 20), P(60, -6 + s * 8 - L * 20), P(56, -24 + s * 5 - L * 14),
                 P(46, -36 + s * 3 - L * 9), P(30, -42 + s - L * 3), P(14, -41)])
    m = c.fill(tail, HR["b"])
    c.shade(m, -lx * 4, 3, HR["sh"])
    c.shade(m, -lx * 1.5, 1.5, HR["dp"])
    c.shade(m, lx * 2, -2, HR["hi"])
    c.line([P(24, -53), P(42, -51 + s - L * 5), P(58, -38 + s * 4 - L * 13), P(66, -16 + s * 7 - L * 20)],
           HR["sh"], clip=m)
    c.line([P(24, -46), P(40, -42 + s * 2 - L * 6), P(52, -30 + s * 4 - L * 12)], HR["dp"], clip=m)
    # 머리끈
    c.fill(ell(d * 19, -50, 4, 7.5, rot=d * -20), RED["b"])
    c.fill(ell(d * 20, -49, 2, 5.5, rot=d * -20), RED["sh"])


def head(c, gog="up", mouth="grin", eye="open", brow=0.0, lens=0.0, sway=0.0, lx=-1,
         sweat=False, look=0.0, firelit=0.0, tail=-1, lift=0.0):
    """얼굴. gog=고글 위치(up/down), lens=렌즈에 비친 불빛 0..1, firelit=불빛 림 강도."""
    c.head_mark((0, -56), (0, -5.5))
    ponytail(c, sway, lx, tail, lift)
    # 뒷머리
    back = c.fill(ell(0, -34, 25, 24), HR["sh"])
    c.shade(back, -lx * 3, 3, HR["dp"])
    # 목
    neck = c.fill(quad((-7, -14), (7, -14), (9, 4), (-9, 4)), SK["b"])
    c.fill(quad((-7, -14), (7, -14), (7, -4.5), (-7, -7)), SK["sh"], clip=neck)
    c.shade(neck, -lx * 2.4, 0, SK["sh"])
    # 귀
    for sx in (-1, 1):
        e = c.fill(ell(sx * 21.5, -28, 4, 6), SK["b"] if sx == lx else SK["sh"])
        c.fill(ell(sx * 21.5, -28, 1.6, 3.2), SK["sh"] if sx == lx else SK["dp"], clip=e)
    # 얼굴
    face = c.fill(blob([(0, -54), (15, -50), (21, -38), (20.5, -25), (16, -14), (8, -7.2),
                        (0, -5.5), (-8, -7.2), (-16, -14), (-20.5, -25), (-21, -38), (-15, -50)]),
                  SK["b"])
    c.shade(face, -lx * 6, 2, SK["sh"])
    c.shade(face, -lx * 2, 1, SK["dp"])
    c.shade(face, lx * 1.5, -0.5, SK["hi"])
    # 턱 밑, 광대 그림자
    c.fill(blob([(-lx * 4, -8), (-lx * 14, -16), (-lx * 18, -26), (-lx * 21, -18), (-lx * 12, -6)]),
           SK["sh"], clip=face)
    # 볼 홍조
    for sx in (-1, 1):
        c.fill(ell(sx * 13, -19, 4.4, 2.6), mix(SK["b"], RED["hi"], 0.62), clip=face)
    # 코
    c.fill(quad((0.5, -24), (3.2, -19.5), (0, -18.2), (-0.6, -19.5)), SK["sh"], clip=face)
    c.dot(-1.6 * -lx, -21.5, SK["hi"], clip=face)

    # 눈
    if gog != "down":
        for sx in (-1, 1):
            ex, ey = sx * 9 + look, -28
            if eye == "closed":
                c.line([(ex - 3.5, ey + 0.5), (ex, ey + 1.8), (ex + 3.5, ey + 0.5)], INK, clip=face)
            else:
                h = 4.6 if eye == "wide" else 3.6
                w = c.fill(ell(ex, ey, 4.4, h), WHITE, clip=face)
                c.fill(ell(ex + look * 0.6, ey + 0.3, 2.9, h - 0.3), "#3a7a5a", clip=w)
                c.fill(ell(ex + look * 0.6, ey + 0.5, 1.7, h - 1.4), INK, clip=w)
                c.dot(ex - 1.3 + look * 0.6, ey - 1.6, WHITE, clip=w)
                # 윗눈꺼풀(속눈썹)
                c.fill(blob([(ex - 5, ey - h + 1.2), (ex, ey - h - 0.8), (ex + 5, ey - h + 1.2),
                             (ex + 4.6, ey - h + 2.4), (ex, ey - h + 0.6), (ex - 4.6, ey - h + 2.4)]),
                       INK, clip=face)
            # 눈썹
            b0 = (ex - sx * 5.5, ey - 7.2 - brow * sx * -1.6)
            b1 = (ex + sx * 5.0, ey - 8.6 + brow * sx * -0.6)
            c.fill(capsule(b0, b1, 1.1, 0.8), HR["dp"], clip=face)

    # 입
    if mouth == "grin":
        mo = c.fill(blob([(-8, -14.5), (0, -13.6), (8, -14.5), (5.5, -9.6), (0, -8.4), (-5.5, -9.6)]),
                    "#5a1e2e", clip=face)
        c.fill(quad((-7, -14.8), (7, -14.8), (5.8, -12.2), (-5.8, -12.2)), WHITE, clip=mo)
        c.fill(ell(0, -9, 3.2, 1.4), "#d45a5a", clip=mo)
    elif mouth == "grit":
        mo = c.fill(blob([(-7, -14), (0, -14.6), (7, -14), (6, -10.4), (0, -9.8), (-6, -10.4)]),
                    "#5a1e2e", clip=face)
        c.fill(rect(-6, -13.6, 12, 2.6), WHITE, clip=mo)
        c.line([(-6, -12.3), (6, -12.3)], "#b9a9a0", clip=mo)
    elif mouth == "open":
        mo = c.fill(ell(0, -12, 4.5, 4.2), "#5a1e2e", clip=face)
        c.fill(rect(-4, -15.8, 8, 2), WHITE, clip=mo)
        c.fill(ell(0, -9.4, 2.8, 1.6), "#d45a5a", clip=mo)
    else:  # flat
        c.line([(-5, -12), (0, -11.4), (5, -12.2)], SK["dp"], clip=face)

    # 앞머리
    bang_l = blob([(-3, -57), (-17, -55), (-25, -42), (-25, -27), (-21, -31), (-18, -40),
                   (-10, -45), (-2, -47), (2, -52)])
    bang_r = blob([(-6, -57), (10, -57), (22, -49), (25, -36), (23, -27), (20, -35), (15, -42),
                   (7, -46), (-1, -47), (-6, -51)])
    top = blob([(-18, -52), (-8, -60), (8, -61), (20, -53), (12, -51), (0, -53), (-10, -51)])
    for p in (bang_r, bang_l, top):
        m = c.fill(p, HR["b"])
        c.shade(m, -lx * 3, 2.5, HR["sh"])
        c.shade(m, lx * 2, -2, HR["hi"])
    # 삐친 머리
    m = c.fill(blob([(-2, -59), (4, -68 - sway), (9, -66 - sway), (6, -58)]), HR["b"])
    c.shade(m, lx * 1.5, -1, HR["hi"])
    c.line([(-12, -54), (-19, -45), (-22, -34)], HR["sh"])
    c.line([(6, -54), (16, -47), (21, -37)], HR["sh"])

    # 고글
    gy = -45 if gog == "up" else -28
    r = 6.2 if gog == "up" else 7.2
    gx = 9.5 if gog == "up" else 9.8
    strap = c.fill(quad((-21.5, gy - 2.6), (21.5, gy - 2.6), (22, gy + 2.6), (-22, gy + 2.6)), GL["sh"])
    c.shade(strap, 0, 1.2, GL["dp"])
    c.fill(rect(-gx + r - 1, gy - 1.4, 2 * (gx - r) + 2, 2.8), BR["sh"])
    for sx in (-1, 1):
        rim = c.fill(ell(sx * gx, gy, r, r), BR["b"])
        c.shade(rim, -lx * 1.6, 1.4, BR["sh"])
        c.shade(rim, lx * 1.2, -1.2, BR["hi"])
        ln = c.fill(ell(sx * gx, gy, r - 1.9, r - 1.9), LENS)
        if lens > 0:  # 렌즈에 비친 불꽃
            gxx = sx * gx
            c.fill(ell(gxx, gy + r * 1.25, r, r * 0.8), mix(HOT[0], HOT[1], lens), clip=ln)
            fh = 2.5 + 4.5 * lens
            c.fill(blob([(gxx - 3.6, gy + r), (gxx - 2.6, gy + 1.5), (gxx - 0.6, gy + 2 - fh), (gxx + 1.2, gy + 0.6),
                         (gxx + 2.8, gy + 1.8), (gxx + 3.6, gy + r)], seg=5), mix(HOT[1], HOT[3], lens), clip=ln)
            c.fill(blob([(gxx - 1.8, gy + r), (gxx - 1.2, gy + 2.6), (gxx - 0.2, gy + 3.4 - fh * 0.6), (gxx + 1.4, gy + 2.8),
                         (gxx + 1.8, gy + r)], seg=5), mix(HOT[3], HOT[4], lens), clip=ln)
        # 유리 반사: 사선 두 줄
        gc = "#8fd0dc" if lens < 0.6 else HOT[4]
        c.fill(quad((sx * gx - r, gy - 0.5), (sx * gx - 0.5, gy - r), (sx * gx + 1.4, gy - r), (sx * gx - r, gy + 1.4)),
               gc, clip=ln)
        c.fill(quad((sx * gx - r, gy + 2.6), (sx * gx + 2.6, gy - r), (sx * gx + 3.4, gy - r), (sx * gx - r, gy + 3.4)),
               gc, clip=ln)
    if gog == "down":
        for sx in (-1, 1):
            c.fill(capsule((sx * (gx - 4.6), gy - r - 0.6 + brow * 0.8), (sx * (gx + 4.8), gy - r - 2.4), 1.25, 0.9),
                   HR["dp"], clip=face)
    if sweat is not None and sweat is not False:
        sy = float(sweat)
        sy = min(sy, 5.0)  # 관자놀이에서 고글 위까지만 흐른다
        c.fill(blob([(-lx * 17.6, -45.5 + sy), (-lx * 16.2, -42 + sy), (-lx * 17.6, -40.2 + sy),
                     (-lx * 19, -42 + sy)]), "#bfeaf2")
        c.fill(ell(-lx * 18.1, -42.6 + sy, 0.7, 0.9), WHITE)
    if firelit > 0:
        c.shade(face, lx * 2.4, 0, HOT[3], alpha=firelit, mode="add")


def torso(c, lx=-1, breath=0.0, up=0.0):
    """몸통. up=1 이면 화면 오른쪽 팔을 치켜든 자세: 그쪽 어깨가 5px 올라가고 반대쪽은 조금 내려간다."""
    b = breath
    ur, dl = 5.0 * up, 1.5 * up
    # 셔츠 몸통
    body = c.fill(blob([(-9, 0), (-22, 3 - b + dl * 0.6), (-33, 10 - b + dl), (-36, 24 + dl * 0.4), (-28, 46), (-25, 80),
                        (25, 80), (28, 46), (36.5, 24 - ur * 0.3), (34, 10 - b - ur), (22, 3 - b - ur * 0.7),
                        (9, 0 - ur * 0.15), (0, 3)]),
                  SHt["b"])
    c.shade(body, -lx * 5, 3, SHt["sh"])
    c.shade(body, -lx * 2, 1.5, SHt["dp"])
    c.shade(body, lx * 1.5, -1, SHt["hi"])
    # 앞치마
    ap = c.fill(blob([(-13, 13 - b), (13, 13 - b), (17, 30), (24, 52), (27, 82), (-27, 82),
                      (-24, 52), (-17, 30)], seg=4), AP["b"], clip=None)
    c.shade(ap, -lx * 5, 2, AP["sh"])
    c.shade(ap, -lx * 2, 1, AP["dp"])
    c.shade(ap, lx * 1.5, -1.2, AP["hi"])
    # 어깨끈
    for sx in (-1, 1):
        st = c.fill(quad((sx * 13, 13 - b), (sx * 9, 14 - b), (sx * 8, -1), (sx * 12, -1)), AP["sh"])
        c.fill(rect(sx * 11 - 2.5, 11 - b, 5, 5), BR["b"])
        c.dot(sx * 11 - lx, 12 - b, BR["hi"], size=2)
    # 셔츠 깃
    for sx in (-1, 1):
        cl = c.fill(quad((sx * 2, 3), (sx * 11, -3), (sx * 14, 4), (sx * 6, 12)), SHt["hi"])
        c.shade(cl, 0, 1.4, SHt["sh"])
    # 주머니
    pk = c.fill(blob([(-10, 40), (10, 40), (9, 54), (0, 57), (-9, 54)], seg=3), AP["sh"], clip=ap)
    c.line([(-10, 40), (10, 40)], AP["dp"], clip=ap)
    c.line([(-6, 44), (6, 44)], AP["b"], clip=pk)
    # 허리끈
    c.fill(rect(-27, 60, 54, 5), GL["sh"], clip=ap)
    c.fill(rect(-4, 59, 8, 7), BR["b"], clip=ap)
    c.fill(rect(-2, 61, 4, 3), BR["dp"], clip=ap)
    return body


CHEST = (0, 24)


def tube(p0, p1, r0, r1=None):
    """양 끝이 평평하게 잘린 관(소매, 끝단 띠). capsule 과 달리 끝이 둥글지 않아 옷이 끝나는 자리가 또렷하다."""
    r1 = r0 if r1 is None else r1
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    n = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / n, dx / n
    return quad((p0[0] + nx * r0, p0[1] + ny * r0), (p1[0] + nx * r1, p1[1] + ny * r1),
                (p1[0] - nx * r1, p1[1] - ny * r1), (p0[0] - nx * r0, p0[1] - ny * r0))


def arm(c, sh, hand, bend=1, lx=-1, l1=34, l2=38, fist=0.0, name="arm", over=None):
    """팔. 어깨 sh, 손 hand. (팔꿈치, 실제 손 위치)를 돌려준다.

    살을 입히는 규칙(QA 의 살 검사가 보는 것과 같다):
    - 마디 길이는 굵기의 2배가 넘어야 한다(짧으면 토막).
    - 소매는 위팔 절반 못 미쳐 평평하게 끝난다. 그 아래 맨 위팔과 팔꿈치가 드러나야 두 마디로 읽힌다.
    - 팔꿈치 바깥에는 뼈가 살짝 튀어나와 꺾이는 점을 만든다.
    - 굵기는 어깨에서 손목까지 줄어들기만 한다. 장갑 깃이 손목보다 넓게 벌어져 주먹과 이어 준다.
    - 부위마다 c.part() 태그를 붙여, 가려진 뒤 실제로 보이는 길이와 굵기를 QA 가 잴 수 있게 한다."""
    el, hand = c.limb2(name, sh, hand, l1, l2, bend, body=CHEST)
    free = None if over is None else ~over  # 몸통 밖으로 나온 부분만 가장자리 음영(어깨가 몸통에 녹아든다)
    U = lambda u: lerp(sh, el, u)
    wrist, g0 = lerp(el, hand, 0.84), lerp(el, hand, 0.68)
    mx, my = (sh[0] + hand[0]) / 2, (sh[1] + hand[1]) / 2
    on_ = math.hypot(el[0] - mx, el[1] - my) or 1.0
    ox, oy = (el[0] - mx) / on_, (el[1] - my) / on_  # 팔꿈치가 튀어나오는 방향
    with c.part(name + ".upper"):
        bare = c.fill(capsule(U(0.3), el, 7.2, 6.6), SK["b"])
        c.shade(bare, -lx * 2.6, 2, SK["sh"])
        c.shade(bare, -lx * 1, 0.8, SK["dp"])
        c.shade(bare, lx * 1, -1, SK["hi"])
    with c.part(name + ".sleeve"):
        up = c.fill([ell(sh[0], sh[1], 9.0, 8.8), tube(sh, U(0.44), 8.8, 8.0)], SHt["b"])
        c.shade(up, -lx * 3, 2, SHt["sh"], clip=free)
        c.shade(up, -lx * 1.2, 1, SHt["dp"], clip=free)
        c.shade(up, lx * 1.2, -1, SHt["hi"], clip=free)
        band = c.fill(tube(U(0.36), U(0.47), 9.0, 8.8), SHt["b"])  # 걷어 올린 끝단
        c.shade(band, -lx * 2.4, 2, SHt["sh"])
        c.fill(tube(U(0.445), U(0.47), 8.8, 8.8), SHt["dp"], clip=band)
    with c.part(name + ".fore"):
        fo = c.fill([ell(el[0], el[1], 6.6, 6.6), ell(el[0] + ox * 2.6, el[1] + oy * 2.6, 5.0, 5.0),
                     capsule(el, wrist, 6.6, 4.9)], SK["b"])
        c.shade(fo, -lx * 2.6, 1.8, SK["sh"])
        c.shade(fo, -lx * 1, 0.8, SK["dp"])
        c.shade(fo, lx * 1, -1, SK["hi"])
        gl = c.fill([capsule(g0, wrist, 7.2, 5.8), capsule(wrist, hand, 5.8, 6.6)]
                    + ([ell(hand[0], hand[1], 8.6, 8.2)] if fist else []), GL["b"])
        c.shade(gl, -lx * 3, 2, GL["sh"])
        c.shade(gl, -lx * 1.2, 1, GL["dp"])
        c.shade(gl, lx * 1.4, -1.2, GL["hi"])
        ax, ay = hand[0] - el[0], hand[1] - el[1]
        n = math.hypot(ax, ay) or 1.0
        px, py = -ay / n * 7.2, ax / n * 7.2
        c.fill(tube(g0, lerp(el, hand, 0.72), 7.4, 7.0), GL["dp"], clip=gl)  # 깃 테두리(세 숏 공통: 벌어진 깃 + 어두운 테)
    return el, hand


def grip_hand(c, hilt, ang, lx=-1, fore=None):
    """검 손잡이를 쥔 주먹. sword() 와 arm() 다음에 그린다(손가락이 손잡이 위로 온다).
    fore = 아래팔 방향 단위벡터(팔꿈치 -> 손). 주면 손등이 손목까지 이어진다.
    자루와 아래팔은 60~110도로 벌어져야 한다. 좁으면 자루 끝이 손목을 파고든다."""
    if fore is not None:
        wp = (hilt[0] - fore[0] * 9, hilt[1] - fore[1] * 9)
        pm = c.fill(capsule(wp, hilt, 6.4, 8.0), GL["sh"])
        c.shade(pm, -lx * 1.2, 1.4, GL["dp"])
        c.shade(pm, lx * 1.2, -1, GL["b"])
    with c.xf(hilt[0], hilt[1], rot=ang, pivot=(0, 0)), c.xf(1.8, 0):
        back = c.fill(blob([(-10.6, 2), (-9.4, -5.2), (4.8, -6), (7.2, 0), (5.8, 8.6), (-7.4, 9.2)], seg=5), GL["sh"])
        c.shade(back, 0, 3, GL["dp"])
        c.fill(rect(-10, -6.6, 16.6, 8.8), GL["dp"])
        for i in range(4):  # 새끼손가락(자루 끝 쪽) -> 집게손가락(날 쪽)
            x = -7.9 + i * 4.3
            fg = c.fill(capsule((x, -5.6), (x, 2.0), 2.05, 1.9), GL["b"])
            c.shade(fg, 1.0, 1.4, GL["sh"])
            c.shade(fg, -0.8, -1, GL["hi"])
        th = c.fill(capsule((5.8, 5.2), (-1.5, 7.2), 2.6, 2.2), GL["b"])  # 엄지는 집게손가락 옆에서 감아 나온다
        c.shade(th, 0, 1.4, GL["sh"])
        c.shade(th, 0, -1, GL["hi"])


def sword(c, hilt, ang, length=96, heat=0.0, glint=-1.0, lx=-1):
    """검. hilt=손 위치, ang=날 방향(도). heat=달궈진 정도, glint=날 위를 지나는 반짝임 위치 0..1."""
    with c.xf(hilt[0], hilt[1], rot=ang):
        # 손잡이
        gp = c.fill(rect(-13, -2.6, 20, 5.2), GL["dp"])
        for x in (-9, -5, -1, 3):
            c.line([(x, -2.6), (x + 2, 2.6)], GL["b"], clip=gp)
        pm = c.fill(ell(-14.5, 0, 3.6, 3.6), BR["b"])
        c.shade(pm, 1, 1.4, BR["sh"])
        c.dot(-15.5, -1.5, BR["hi"])
        # 가드
        gd = c.fill(blob([(7, -11), (11, -9), (12, 0), (11, 9), (7, 11), (5, 4), (5, -4)], seg=4), BR["b"])
        c.shade(gd, 1.6, 1.4, BR["sh"])
        c.shade(gd, -1, -1.2, BR["hi"])
        # 날
        L = length
        blade = quad((11, -6), (L - 12, -6), (L, 0), (L - 12, 6), (11, 6))
        bm = c.fill(blade, ST["b"])
        c.fill(quad((11, 0), (L, 0), (L - 12, 6), (11, 6)), ST["sh"], clip=bm)
        c.fill(quad((11, -1.2), (L - 6, -1.2), (L - 4, 0), (L - 6, 1.2), (11, 1.2)), ST["dp"], clip=bm)
        c.fill(quad((11, -6), (L - 12, -6), (L - 10, -4.8), (11, -4.8)), ST["hi"], clip=bm)
        if heat > 0:
            hot = mix(HOT[1], HOT[4], heat)
            c.fill(blade, hot, clip=bm, alpha=clamp(heat * 1.4))
            c.fill(quad((11, 0), (L, 0), (L - 12, 6), (11, 6)), mix(HOT[0], HOT[3], heat), clip=bm,
                   alpha=clamp(heat * 1.4))
            c.glow(bm, HOT[2], r=5, strength=0.9 * heat)
        if 0 <= glint <= 1:
            gx = 11 + (L - 11) * glint
            c.fill(quad((gx - 7, -7), (gx - 1, -7), (gx + 5, 7), (gx - 1, 7)), WHITE, clip=bm)
            c.fill(quad((gx + 3, -7), (gx + 5, -7), (gx + 11, 7), (gx + 9, 7)), WHITE, clip=bm)
        return bm


def star(c, x, y, r, colr=WHITE, rot=0.0):
    """네 갈래 반짝임."""
    with c.xf(x, y, rot=rot):
        c.fill(quad((-r, 0), (0, -r * 0.18), (r, 0), (0, r * 0.18)), colr)
        c.fill(quad((0, -r), (r * 0.18, 0), (0, r), (-r * 0.18, 0)), colr)
        c.fill(ell(0, 0, r * 0.28, r * 0.28), colr)


film = Film(384, 216, fps=24, bars=18, palette_lock=96)



def backdrop(c, gx, gy, r=380, hot=True):
    """어두운 대장간 배경: 불 쪽(gx,gy)에서 번지는 따뜻한 빛."""
    cols = [BG[0], BG[1], BG[2], BG[3], BG[4]] + (["#6e2f3e", "#a3452f"] if hot else [])
    c.ramp(c.radial(gx, gy, r, r * 0.8), cols, dither=0.3)


def embers(c, f, n=18, x0=-200, x1=200, y0=110, rise=1.6, seed=3, life=40):
    for i in range(n):
        t = (f + rnd(seed, i, 1) * life) % life
        x = x0 + (x1 - x0) * rnd(seed, i, 2) + math.sin(t * 0.2 + i) * 6
        y = y0 - t * rise * (0.6 + rnd(seed, i, 3))
        k = t / life
        c.dot(x, y, HOT[4] if k < 0.3 else HOT[3] if k < 0.65 else HOT[1], size=2 if rnd(seed, i, 4) > 0.6 and k < 0.5 else 1)


# ----------------------------------------------------------------------------
# 숏 0: 게임 화면 (본편의 작은 스프라이트)
# ----------------------------------------------------------------------------
SPR = ["......oooo......",
       ".....oooooo.o...",
       "....oooooooooO..",
       "....ogkgogkgoO..",
       "...OossssssoOO..",
       "...OsskssksoO.O.",
       "....ssssssss..O.",
       "....ssssssss..O.",
       ".....wwwwww.....",
       "...wwwaaaawww...",
       "...wswaaaawsw...",
       "...sswaaaawss...",
       "...bb.aaaa.bb...",
       "......aaaa......",
       "......a..a......",
       ".....bb..bb....."]
SPR = [r[::-1] for r in SPR]
SPC = {"o": HR["b"], "O": HR["sh"], "s": SK["b"], "k": INK, "g": BR["b"], "a": AP["b"], "w": SHt["b"],
       "b": GL["sh"]}


def sprite(c, x, y, rows=SPR, pal=SPC):
    for r, row in enumerate(rows):
        for q, ch in enumerate(row):
            if ch != ".":
                c.fill(rect(x + q, y + r, 1, 1), pal[ch])


@film.shot("게임", 26, "본편 화면. 작은 스프라이트가 모루 앞에서 강화 버튼을 누른다")
def s_game(c, f, u):
    c.bars = 0
    S = 3  # 본편은 128x72 해상도를 3배로 보여 준다
    c.camera(64 * S, 36 * S, 1)
    with c.xf(sx=S):
        c.fill(rect(0, 0, 128, 72), "#2a2233")
        for ty in range(0, 5):
            for tx in range(0, 8):
                c.fill(rect(tx * 16, 40 + ty * 16 - 8, 15, 15), "#4a3a48" if (tx + ty) % 2 else "#433442")
        c.fill(rect(0, 0, 128, 32), "#35283a")
        for tx in range(0, 128, 8):
            c.fill(rect(tx, 30, 7, 2), "#241b2a")
        # 화로
        c.fill(rect(14, 12, 30, 26), "#5a4654")
        c.fill(rect(14, 12, 30, 3), "#7a6270")
        c.fill(rect(20, 20, 18, 14), "#1a0d14")
        fl = on(f, 4) % 8 < 4
        c.fill(rect(22, 26 - (2 if fl else 0), 14, 8 + (2 if fl else 0)), HOT[2])
        c.fill(rect(25, 29 - (1 if fl else 0), 8, 5 + (1 if fl else 0)), HOT[3])
        # 모루
        c.fill(rect(74, 40, 20, 5), ST["sh"])
        c.fill(rect(70, 41, 5, 3), ST["sh"])
        c.fill(rect(79, 45, 10, 5), ST["dp"])
        c.fill(rect(76, 50, 16, 3), ST["dp"])
        # 스프라이트(2프레임 아이들)
        bob = 1 if on(f, 6) % 12 < 6 else 0
        c.fill(rect(53, 53, 12, 2), "#2a2030")
        sprite(c, 51, 37 + bob)
        # 버튼
        press = 12 <= f < 16
        bx, by = 40, 6 + (1 if press else 0)
        c.fill(rect(bx - 1, by - 1, 50, 15), INK)
        c.fill(rect(bx, by, 48, 13), "#fff2c0" if press else BR["b"])
        c.fill(rect(bx, by + 11, 48, 2), BR["sh"])
    c.text("강화하기", 40 * S + 72, (6 + (1 if 12 <= f < 16 else 0)) * S + 18, size=20, c=INK)
    if f >= 12:
        r = key(f, [(12, 300), (25, 0, "in")])
        c.iris((51 + 8) * S, (37 + 8) * S, r, "#000000")


# ----------------------------------------------------------------------------
# 숏 1: 불씨
# ----------------------------------------------------------------------------
@film.shot("불씨", 30, "검은 화면에서 화로가 확 붙는다. 레터박스가 내려온다")
def s_ember(c, f, u):
    p = on(f, 2)
    c.bars = int(key(f, [(0, 0), (8, 18, "out")]))
    c.camera(0, 0, key(f, [(0, 1.0), (29, 1.16, "lin")]))
    k = key(f, [(0, 0.0), (5, 0.05), (9, 1.35, "snap"), (17, 1.0, "io")])
    fl = 0.85 + 0.3 * rnd(on(f, 3), 7)
    c.fill(rect(-300, -200, 600, 400), BG[2])
    for row in range(-9, 10):
        y = row * 14
        for q in range(-11, 12):
            x = q * 30 + (15 if row % 2 else 0)
            tone = rnd(row, q, 1)
            c.fill(rect(x + 1, y + 1, 28, 12), BG[3] if tone > 0.78 else BG[1] if tone < 0.2 else BG[2])
            c.fill(rect(x + 1, y + 1, 28, 1), mix(BG[3], BG[4], 0.4) if tone > 0.5 else BG[3])
    arch = [rect(-64, -18, 128, 80), ell(0, -18, 64, 56)]
    ring = c.fill(arch, "#4a3446")
    c.shade(ring, 0, -2, "#6a4a5a")
    for a in range(190, 360, 20):
        ar = math.radians(a)
        c.line([(math.cos(ar) * 48, -18 + math.sin(ar) * 42), (math.cos(ar) * 64, -18 + math.sin(ar) * 56)], BG[1])
    slab = c.fill(rect(-84, 60, 168, 14), "#4a3446")
    c.fill(rect(-84, 60, 168, 2), "#6a4a5a")
    c.light(c.radial(0, 30, 210 * k, 170 * k), "#ff7a2a", strength=0.6 * min(k, 1.2) * fl, steps=5)
    inner = c.fill([rect(-48, -14, 96, 74), ell(0, -14, 48, 42)], "#140810")
    if k > 0.02:
        c.ramp(c.radial(0, 52, 80 * k, 86 * k), ["#140810", HOT[0], HOT[1], HOT[2], HOT[3]], dither=0.35,
               clip=inner & (c.radial(0, 52, 80 * k, 86 * k) > 0.02))
        for jx in range(7):
            x = -36 + jx * 12 + rnd(jx, 3) * 4
            h = (30 + rnd(jx, 5) * 26) * k * (0.75 + 0.3 * math.sin(p * 0.9 + jx * 2.1))
            w = math.sin(p * 0.7 + jx * 1.7) * 5
            for sc, cc in ((1.0, HOT[2]), (0.66, HOT[3]), (0.36, HOT[4])):
                c.fill(blob([(x - 9 * sc, 58), (x - 6 * sc, 58 - h * 0.5 * sc), (x + w * sc, 58 - h * sc),
                             (x + 6 * sc, 58 - h * 0.42 * sc), (x + 9 * sc, 58)], seg=5), cc, clip=inner)
    for i in range(11):
        x = -45 + i * 9 + rnd(i, 1) * 3
        y = 53 + rnd(i, 2) * 5
        rr = 6 + rnd(i, 3) * 3
        coal = c.fill(blob([(x + math.cos(a) * rr * (0.75 + 0.4 * rnd(i, a)), y + math.sin(a) * rr * 0.8 * (0.75 + 0.4 * rnd(i, a, 2)))
                            for a in (0, 1.05, 2.1, 3.14, 4.2, 5.25)], seg=2), "#2a1218", clip=inner)
        if k > 0.1:
            c.shade(coal, 0, -1.6, HOT[2] if rnd(i, on(f, 3)) > 0.4 else HOT[3])
            c.line([(x - 3, y + 1), (x, y - 1), (x + 3, y + 2)], HOT[3] if rnd(i, on(f, 4), 9) > 0.5 else HOT[1], clip=coal)
    if f >= 8:
        embers(c, f - 8, n=22, x0=-44, x1=44, y0=50, rise=2.0, seed=5, life=26)
    c.light(c.radial(0, 34, 260, 200), HOT[3], strength=key(f, [(5, 0), (8, 0.9, "snap"), (14, 0, "out")]), steps=4)
    c.dark(1 - c.radial(192, 108, 300, 190, screen=True), BG[0], strength=0.9, steps=5)
    c.flash(BG[0], alpha=key(f, [(0, 1), (5, 0.9), (8, 0, "snap")]))
    if 8 <= f < 13:
        c.shake = shake(f, 8, 2, 5, seed=1)


# ----------------------------------------------------------------------------
# 숏 2: 손 (망치를 움켜쥔다)
# ----------------------------------------------------------------------------
def big_hammer(c, lit=1.0):
    hd = c.fill(capsule((-60, 0), (50, 0), 4.6, 5.4), "#b9824e")
    c.shade(hd, 0, 2, "#7c4c36")
    c.shade(hd, 0, -1.2, "#e6b676")
    for x in (-56, -49):
        c.fill(rect(x, -5, 3, 10), GL["dp"], clip=hd)
    head = c.fill(quad((42, -27), (92, -27), (98, -21), (98, 20), (92, 26), (42, 26), (36, 20), (36, -21)), ST["sh"])
    c.fill(rect(32, -27, 70, 9), ST["b"], clip=head)      # 윗면
    c.fill(rect(32, -27, 70, 2), ST["hi"], clip=head)
    c.fill(rect(32, 12, 70, 16), ST["dp"], clip=head)     # 아랫면
    c.fill(rect(32, 22, 70, 6), ST["dk"], clip=head)
    c.fill(rect(92, -27, 6, 54), mix(HOT[2], ST["hi"], 0.35), clip=head, alpha=lit)  # 불 쪽 모서리
    c.fill(rect(36, -27, 5, 54), ST["dk"], clip=head, alpha=0.5)
    return head


def big_hand(c, curl=1.0, lx=-1):
    """화면을 꽉 채우는 장갑 낀 손. 원점=손잡이 중심, curl 0=편 손, 1=꽉 쥔 손.
    위에서부터: 크림 소매(화면 밖) -> 맨 팔뚝 -> 장갑 깃 -> 손등 -> 손잡이를 감은 손가락, 아래로 엄지."""
    fore = c.fill(capsule((-37, -50), (-124, -270), 21, 26), SK["b"])
    c.shade(fore, 6, 2, SK["sh"])
    c.shade(fore, 2.5, 1, SK["dp"])
    c.shade(fore, -2, 0, HOT[3])
    cuff = c.fill(quad((-50, -20), (-2, -32), (-8, -58), (-64, -44)), GL["b"])
    c.shade(cuff, 7, 2, GL["sh"])
    c.shade(cuff, 3, 1, GL["dp"])
    c.shade(cuff, -2, 0, HOT[3])
    c.fill(quad((-67, -46), (-6, -62), (-4, -54), (-64, -38)), GL["dp"])
    c.line([(-63, -39), (-5, -55)], GL["hi"])
    if curl > 0.5:  # 엄지는 머리 쪽(집게손가락 쪽)에서 손잡이 밑으로 감아 나온다
        th = c.fill(capsule((9, 3), (-8, 11), 5.6, 4.8), GL["b"])
        c.shade(th, 0, 2, GL["sh"])
        c.shade(th, -1.4, 0, HOT[3])
    back = c.fill(blob([(-46, -6), (-46, -22), (-34, -33), (-12, -35), (4, -27), (10, -12), (8, -2), (-20, 1)]),
                  GL["b"])
    c.shade(back, 4, 3, GL["sh"])
    c.shade(back, -2, -1, HOT[3])
    c.shade(back, 0, -1.5, GL["hi"])
    c.line([(-41, -17), (-24, -25), (-4, -21), (5, -14)], GL["sh"], clip=back)
    for i in range(4):
        x = -39 + i * 12.6
        ln = lerp(26, (2.2, 4.6, 5.6, 4.2)[i], curl)  # 새끼손가락(자루 끝 쪽)이 가장 짧다
        sp = (1 - curl) * (i - 1.5) * 4
        c.fill(capsule((x, -9), (x + sp, ln), 6.4, 5.8), GL["dp"])
        fg = c.fill(capsule((x, -9), (x + sp, ln), 5.6, 5.0), GL["b"])
        c.shade(fg, 2.4, 2.4, GL["sh"])
        c.shade(fg, -1.4, 0, HOT[3])
        c.shade(fg, 0, -1.2, GL["hi"])
        c.fill(ell(x, -11, 3.8, 2.8), GL["hi"], clip=fg)


@film.shot("손", 24, "장갑 낀 손이 위에서 떨어져 망치를 움켜쥐고 뽑아 든다")
def s_grab(c, f, u):
    c.camera(*key(f, [(0, (-6, -6, 1.3)), (6, (-8, -6, 1.3), "lin"), (8, (-4, -2, 1.46), "snap"),
                      (18, (-4, -4, 1.4), "io"), (23, (-10, -14, 1.4), "in")]))
    if 7 <= f < 12:
        c.shake = shake(f, 7, 4, 5, seed=2)
    backdrop(c, -260, -30, 460)
    bench = c.fill(rect(-300, 26, 600, 160), "#4e2e32")
    c.fill(rect(-300, 26, 600, 3), "#9a5a3c")
    c.fill(rect(-300, 29, 600, 6), "#2c1822")
    for i in range(7):
        y = 42 + i * 9
        c.line([(-300, y), (-40 + rnd(i) * 80, y + 1), (300, y)], "#3c2229")
    lift = key(f, [(0, 0), (17, 0, "hold"), (19, 4, "io"), (21, -30, "in"), (23, -104, "lin")])
    drop = key(f, [(0, -260), (5, -260, "hold"), (7, 0, "in")])
    curl = key(f, [(0, 0.0), (7, 0.15, "hold"), (9, 1.0, "snap")])
    squash = key(f, [(7, 1.0), (8, 0.86, "snap"), (11, 1.0, "back")]) if f >= 7 else 1.0
    rot = key(f, [(19, 0), (23, -14, "in")]) if f >= 19 else 0
    mirror = c.xf(sx=-1, sy=1)  # 단조 숏과 같은 방향: 망치 머리가 왼쪽, 팔은 오른쪽 위에서 온다
    mirror.__enter__()
    # 그림자
    c.fill(ell(10, 30, 96, 5), "#2c1822", alpha=0.8 if lift > -10 else 0)
    if f >= 21:  # 뽑아 올릴 때: 지나온 자리에 짧고 불투명한 속도선(반투명 잔상은 탁해 보인다)
        for i in range(9):
            x = (38 + i * 7.2) if i < 5 else (-46 + (i - 5) * 13)
            y0 = lift + (28 if i < 5 else 14) + rnd(i, 3) * 6
            ln = 16 + rnd(i, 5) * 30
            c.fill(rect(x, y0, 2, ln), "#ffe9b0" if i % 2 else "#e0a868")
    with c.xf(0, lift, rot=rot, pivot=(-20, 0)):
        head = big_hammer(c)
    if f in (2, 3, 4, 5):
        kk = {2: 0.5, 3: 1.0, 4: 0.7, 5: 0.3}[f]
        star(c, 96, -26, 13 * kk)
    if f == 6:  # 스미어: 떨어지는 손을 세로로 늘인다
        with c.xf(-14, -40, sy=2.2, pivot=(0, 0)):
            lay = c.layer()
            big_hand(lay, curl=0.0)
            c.comp(lay, 0.85)
        for i in range(6):
            x = -62 + i * 14
            c.fill(rect(x, -200, 2, 150), GL["hi"], alpha=0.5)
    elif f >= 7:
        with c.xf(-14, drop + lift, rot=rot, sy=squash, pivot=(0, 6)):
            big_hand(c, curl=curl)
    if 7 <= f < 12:  # 내려앉는 충격: 작업대를 따라 퍼지는 짧은 선
        t = (f - 7) / 5
        for i in range(6):
            d = 1 if i % 2 else -1
            x0 = d * (40 + (i // 2) * 22 + ease(t, "out") * 50) - 18
            c.fill(rect(min(x0, x0 + d * 14 * (1 - t)), 21 - (i // 2) * 3, 14 * (1 - t) + 1, 2), "#f0d8b0")
    mirror.__exit__(None, None, None)
    if f == 7:
        c.flash(WHITE, 0.35)
    embers(c, f, n=10, x0=-220, x1=-60, y0=40, rise=1.5, seed=9)


# ----------------------------------------------------------------------------
# 숏 3: 단조 (세 번 내리친다)
# ----------------------------------------------------------------------------
STRIKES = [10, 26, 39]
PIV = (126, -34)
HIT = (-10, -8)


def hammer_angle(f):
    ks = [(0, 42)]
    for i, fs in enumerate(STRIKES):
        last = i == len(STRIKES) - 1
        stop = 5 if last else 2
        ks += [(fs - 4, 44, "io"), (fs - 2, 50, "out"), (fs - 1, 20, "lin"), (fs, 0, "lin"),
               (fs + stop, 0, "hold"), (fs + stop + 3, 10, "out")]
        if not last:
            ks.append((STRIKES[i + 1] - 5, 42, "io"))
    return key(f, ks)


def anvil(c, glow=0.0):
    stump = c.fill(rect(-40, 56, 74, 80), "#5a3830")
    c.shade(stump, 6, 0, "#3a222a")
    c.shade(stump, -2, 0, "#a85c38")
    c.fill(rect(-40, 56, 74, 3), "#8a5438")
    for x in (-26, -8, 12):
        c.line([(x, 60), (x + 2, 130)], "#3a222a", clip=stump)
    a = c.fill(quad((-98, 3), (-62, -3), (40, -3), (48, 3), (42, 13), (22, 17), (15, 34), (32, 44), (36, 57),
                    (-46, 57), (-42, 44), (-25, 34), (-32, 17), (-62, 14)), ST["dp"])
    c.shade(a, 5, 3, ST["dk"])
    c.fill(quad((-98, 3), (-62, -3), (40, -3), (48, 3), (-62, 3.5)), ST["sh"], clip=a)
    c.fill(rect(-62, -3, 104, 2), ST["b"], clip=a)
    c.shade(a, -2, 0, HOT[2])
    c.shade(a, -1, 0, HOT[3])
    if glow > 0:
        c.fill(rect(-70, -3, 106, 2), HOT[3], clip=a, alpha=clamp(glow) * 0.8)
    return a


def hot_blade(c, heat=1.0, flare=0.0):
    b = quad((-88, -7), (-74, -11), (26, -11), (26, -3), (-74, -3))
    m = c.fill(b, mix(HOT[2], HOT[4], clamp(heat * 0.7 + flare)))
    c.fill(quad((-84, -6.5), (-72, -6), (26, -6), (26, -4), (-72, -4)), mix(HOT[1], HOT[3], clamp(heat * 0.6 + flare)), clip=m)
    c.fill(rect(-60, -10, 70, 1.5), HOT[4], clip=m)
    tang = c.fill(rect(26, -9, 18, 4), mix(HOT[0], HOT[1], heat))
    return m


def tongs(c):
    for dy in (0, 5):
        t = c.fill(capsule((34, -8 + dy * 0.4), (150, 40 + dy), 2.2, 2.6), ST["dk"])
        c.shade(t, 0, -1, ST["dp"])
    g = c.fill([ell(128, 34, 14, 12), capsule((128, 34), (190, 70), 12, 15)], GL["b"])
    c.shade(g, 3, 3, GL["sh"])
    c.shade(g, -1.5, -1.5, GL["hi"])
    for i in range(3):
        fg = c.fill(capsule((118 + i * 7, 26 + i * 3), (114 + i * 7, 38 + i * 3), 3.6, 3.2), GL["b"])
        c.shade(fg, 1.5, 1.5, GL["sh"])
        c.shade(fg, -1, -1, GL["hi"])


def hammer_arm(c, a, smear=False):
    with c.xf(rot=a, pivot=PIV):
        if smear:
            c.fill(wedge(PIV[0], PIV[1], 180 - 2, 180 + 44, 104, 160, n=10), "#fff6d0", alpha=0.9)
            c.fill(wedge(PIV[0], PIV[1], 180 + 18, 180 + 60, 112, 152, n=10), HOT[3], alpha=0.6)
        hd = c.fill(capsule((92, -29), (-10, -31), 4.8, 5.2), "#b9824e")
        c.shade(hd, 0, 2, "#7c4c36")
        c.shade(hd, 0, -1.2, "#e6b676")
        c.fill(rect(84, -35, 4, 12), GL["dp"], clip=hd)
        head = c.fill(quad((-32, -54), (8, -54), (13, -49), (13, -13), (9, -8), (-29, -8), (-35, -13), (-35, -49)), ST["sh"])
        c.fill(rect(-36, -54, 50, 9), ST["b"], clip=head)
        c.fill(rect(-36, -54, 50, 2), ST["hi"], clip=head)
        c.fill(rect(-36, -22, 50, 16), ST["dp"], clip=head)
        c.fill(rect(-36, -12, 50, 5), HOT[2], clip=head)
        c.fill(rect(-35, -54, 4, 50), mix(HOT[3], ST["hi"], 0.4), clip=head)
        c.fill(rect(8, -54, 6, 50), ST["dk"], clip=head, alpha=0.5)
        # 팔: 주먹에서 팔꿈치로 비스듬히 올라가고, 위팔(소매)은 화면 밖 어깨로 이어진다
        wrist, elbow, shoulder = (62, -36), (104, -100), (262, -110)
        P = lambda u: (elbow[0] + (wrist[0] - elbow[0]) * u, elbow[1] + (wrist[1] - elbow[1]) * u)
        c.limb_mark("망치팔", shoulder, elbow, (57, -31))
        c.hold("망치팔", 0)
        Q = lambda u: (shoulder[0] + (elbow[0] - shoulder[0]) * u, shoulder[1] + (elbow[1] - shoulder[1]) * u)
        with c.part("망치팔.upper"):
            bare = c.fill(capsule(Q(0.5), elbow, 17, 14.5), SK["b"])  # 소매 밑으로 드러난 맨 위팔과 팔꿈치
            c.shade(bare, 0, 5, SK["sh"])
            c.shade(bare, 0, 2, SK["dp"])
            c.shade(bare, -1, -2, SK["hi"])
            sl = c.fill(capsule(shoulder, Q(0.6), 26, 20), SHt["b"])
            c.shade(sl, 0, 6, SHt["sh"])
            c.shade(sl, 0, 2, SHt["dp"])
            c.shade(sl, -1, -2, SHt["hi"])
            cf = c.fill(capsule(Q(0.57), Q(0.66), 21, 21), SHt["hi"])  # 걷어 올린 끝단
            c.shade(cf, 2, 5, SHt["sh"])
            c.shade(cf, 0.8, 2, SHt["dp"])
        with c.part("망치팔.fore"):
            fo = c.fill([ell(elbow[0], elbow[1], 14.5, 14.5), capsule(elbow, P(0.8), 14.5, 10)], SK["b"])
            c.shade(fo, 4, 3, SK["sh"])
            c.shade(fo, 1.6, 1.2, SK["dp"])
            c.shade(fo, -1.5, -1.5, SK["hi"])
            c.line([(elbow[0] + 6, elbow[1] + 11), (elbow[0] + 15, elbow[1] + 4)], SK["dp"], width=2, clip=fo)  # 팔꿈치 안쪽 주름
            # 장갑 깃: 팔꿈치 쪽이 넓고 손목에서 좁아진다
            gc = c.fill(capsule(P(0.58), P(0.96), 14, 10.5), GL["b"])
            c.shade(gc, 3, 4, GL["sh"])
            c.shade(gc, 1.2, 1.6, GL["dp"])
            c.shade(gc, -1.2, -2, GL["hi"])
            g0 = P(0.58)
            c.line([(g0[0] - 11.7, g0[1] - 7.7), (g0[0] + 11.7, g0[1] + 7.7)], GL["dp"], width=2, clip=gc)
        tag_hand = c.part("망치팔.hand")
        tag_hand.__enter__()
        gl = c.fill(blob([(76, -50), (62, -55), (47, -52), (39, -42), (40, -30), (46, -20), (60, -15), (73, -20),
                          (79, -36)], seg=5), GL["b"])
        c.shade(gl, 3, 4, GL["sh"])
        c.shade(gl, 1.2, 1.6, GL["dp"])
        c.shade(gl, -1.2, -2, GL["hi"])
        c.line([(47, -43), (58, -46), (70, -44)], GL["hi"], clip=gl)   # 손등과 손가락 사이의 마디 줄
        for i in range(4):  # 손등 아래로 자루를 감아 내려간 손가락
            x = 45 + i * 7.6
            c.fill(capsule((x, -38), (x - 1, -24), 4.6, 4.2), GL["dp"])
            fg = c.fill(capsule((x, -38), (x - 1, -24), 3.7, 3.3), GL["b"])
            c.shade(fg, 1.2, 2, GL["sh"])
            c.shade(fg, -1, -1.2, GL["hi"])
        th = c.fill(capsule((60, -19), (47, -25), 4.8, 4.0), GL["b"])  # 엄지는 머리 쪽(집게손가락 쪽)
        c.shade(th, 0, 1.8, GL["sh"])
        c.shade(th, 0, -1, GL["hi"])
        tag_hand.__exit__(None, None, None)


def rack(c):
    c.fill(rect(-300, -92, 600, 4), BG[0])
    for i, x in enumerate((-150, -110, -64, 70, 118, 160)):
        c.fill(rect(x, -90, 3, 26 + (i % 3) * 8), BG[0])
        if i % 2:
            c.fill(rect(x - 6, -64 + (i % 3) * 8, 15, 9), BG[0])
        else:
            c.fill(ell(x + 1.5, -58 + (i % 3) * 8, 6, 8), BG[0])


def forge_set(c, f, a, flare, smear=False, lit=True):
    anvil(c, glow=(0.4 + flare * 0.6) if lit else 0)
    tongs(c)
    bm = hot_blade(c, 1.0 - 0.1 * (f / 58), flare)
    if lit:
        c.glow(bm, HOT[2], r=4, strength=0.55 + flare * 0.5)
        c.fill(rect(-66, -8.5, 84, 2), HOT[4], clip=bm)
    hammer_arm(c, a, smear)
    return bm


@film.shot("단조", 58, "달군 날을 세 번 내리친다. 스미어 -> 임팩트 프레임 -> 불꽃, 흔들림")
def s_forge(c, f, u):
    a = hammer_angle(f)
    zoom, cx, cy = 1.14, -6.0, -18.0 - a * 0.62  # 카메라가 망치를 따라 올라갔다가 같이 내리꽂힌다
    for i, fs in enumerate(STRIKES):
        if f >= fs:
            amp = (0.08, 0.1, 0.22)[i]
            zoom += amp * (1 - ease(clamp((f - fs) / (22 if i == 2 else 9)), "out")) + 0.04
            c.shake = max(c.shake, shake(f, fs + (3 if i == 2 else 1), (3, 4, 7)[i], (5, 5, 9)[i], seed=i),
                          key=lambda v: abs(v[0]) + abs(v[1]))
    c.camera(cx, cy, zoom)
    since = min([f - fs for fs in STRIKES if f >= fs], default=99)
    flare = clamp(1 - since / 8)
    hit_i = next((i for i, fs in enumerate(STRIKES) if f == fs or (i == 2 and f == fs + 1)), None)

    if hit_i is not None:
        # 임팩트 프레임: 두 색만 쓴다. 마지막 타격은 2프레임(둘째는 반전)
        last = hit_i == 2
        second = last and f == STRIKES[2] + 1
        bgc, ink, pop = ("#ff8c2b", "#1a0812", "#fff6d0") if second else ("#fff6d0", "#1a0812", "#fff6d0")
        c.flash(bgc, 1.0)
        c.speedlines(HIT[0], HIT[1], n=44 if last else 30, seed=f, c=ink, r0=100 if last else 84, r1=560,
                     width=(1.0, 4.2))
        lay = c.layer()
        forge_set(lay, f, a + 7, flare, lit=False)  # 망치를 살짝 띄워 모루와 한 덩어리가 되지 않게
        c.comp(lay, flat=ink)
        spikes = 14 if last else 10
        for grow_, cc in ((5, ink), (0, pop)):
            pts = []
            for q in range(spikes * 2):
                rr = ((74 if last else 52) + rnd(hit_i, q) * (44 if last else 24)) if q % 2 == 0 else (26 if last else 19)
                rr += grow_ if q % 2 == 0 else grow_ * 0.6
                an = math.radians(q * 180 / spikes + f * 9)
                pts.append((HIT[0] + math.cos(an) * rr, HIT[1] - 2 + math.sin(an) * rr * 0.6))
            c.fill(quad(*pts), cc)
        if second:
            c.fill(quad((-88, -7), (-74, -11), (26, -11), (26, -3), (-74, -3)), ink)
        return

    backdrop(c, -330, -10, 520)
    rack(c)
    c.fill(rect(-300, 132, 600, 60), BG[0])
    forge_set(c, f, a, flare, smear=any(f == fs - 1 for fs in STRIKES))
    # 불꽃: 한 프레임 전 위치와 이어 그어 꼬리를 만든다
    for i, fs in enumerate(STRIKES):
        age = f - fs
        if age < 0:
            continue
        kw = dict(speed=(4, 14), gravity=0.16, drag=0.88, life=(6, 13) if i < 2 else (8, 17), ang=(185, 355), origin=HIT)
        now = {q[3]: q for q in burst(i + 1, (28, 34, 70)[i], age, **kw)}
        prev = {q[3]: q for q in burst(i + 1, (28, 34, 70)[i], max(0, age - 1.4), **kw)}
        for j, (x, y, kk, _) in now.items():
            if j in prev:
                c.line([(prev[j][0], prev[j][1]), (x, y)], HOT[4] if kk < 0.35 else HOT[3] if kk < 0.7 else HOT[1])
            if kk < 0.5 and j % 3 == 0:
                c.dot(x, y, WHITE, size=2)
    c.light(c.radial(HIT[0], HIT[1], 170, 120), HOT[2], strength=flare * 0.5)
    if since == 1 or (since == 2 and f > STRIKES[2]):
        c.light(c.radial(HIT[0], HIT[1], 420, 300), HOT[2], strength=0.2)
    c.dark(1 - c.radial(192, 108, 330, 215, screen=True), BG[0], strength=0.7)


# ----------------------------------------------------------------------------
# 숏 4: 얼굴
# ----------------------------------------------------------------------------
CLANG = [3, 12]


@film.shot("얼굴", 30, "고글에 불빛이 번쩍인다. 이를 악물다가 씩 웃는다")
def s_face(c, f, u):
    p = on(f, 2)
    grin = f >= 20
    z = key(f, [(0, 2.55), (19, 2.75, "lin"), (20, 3.05, "snap"), (29, 3.1, "lin")])
    c.camera(key(f, [(0, 3.0), (29, 0.5, "lin")]), -30, z)
    lens = 0.22
    for cl in CLANG:
        if f >= cl:
            lens = max(lens, key(f, [(cl, 1.0), (cl + 9, 0.22, "out")]))
            c.shake = max(c.shake, shake(f, cl, 3, 4, seed=cl), key=lambda v: abs(v[0]) + abs(v[1]))
    backdrop(c, -150, -40, 330)
    c.light(c.radial(-120, -30, 190, 160), HOT[2], strength=0.25 + lens * 0.5, steps=4)
    embers(c, f, n=12, x0=-70, x1=70, y0=10, rise=1.2, seed=12, life=30)
    c.dark(1 - c.radial(192, 108, 320, 210, screen=True), BG[0], strength=0.6, steps=4)  # 인물을 얹기 전에
    pop = key(f, [(20, 1.07), (24, 1.0, "back")]) if grin else 1.0
    lay = c.layer()
    with lay.xf(0, 0, sx=pop, sy=2 - pop, pivot=(0, -5)):
        torso(lay, lx=-1)
        head(lay, gog="down", mouth="grin" if grin else "grit", lens=lens, sway=math.sin(p * 0.5) * 1.5,
             lx=-1, sweat=None if grin else (p - 4) * 0.5 if p >= 4 else None, firelit=lens * 0.9,
             lift=0.25 + 0.08 * math.sin(p * 0.6), brow=0.6)
    c.comp(lay, outline="#4a1630")
    if grin and f < 27:
        kk = key(f, [(20, 0.3), (21, 1.0, "snap"), (27, 0.0, "in")])
        star(c, 13, -32, 9 * kk, rot=f * 8)
    if f in CLANG:
        c.flash(HOT[4], 0.3)


# ----------------------------------------------------------------------------
# 숏 5: 담금질
# ----------------------------------------------------------------------------
@film.shot("담금질", 32, "달군 날을 물통에 꽂는다. 김이 화면을 덮는다")
def s_quench(c, f, u):
    p = on(f, 2)
    c.camera(*key(f, [(0, (0, -8, 1.0)), (6, (0, -10, 1.04), "lin"), (8, (0, 0, 1.2), "snap"), (31, (0, -14, 1.12), "io")]))
    if 8 <= f < 16:
        c.shake = shake(f, 8, 5, 8, seed=7)
    backdrop(c, -340, -40, 500)
    c.fill(rect(-300, 92, 600, 80), BG[0])
    # 물통
    brl = c.fill(blob([(-112, 40), (-118, 96), (-104, 150), (104, 150), (118, 96), (112, 40)], seg=4), "#6a4034")
    c.shade(brl, 8, 0, "#3e2430")
    c.shade(brl, -3, 0, "#b06a3c")
    for x in range(-96, 100, 24):
        c.line([(x, 44), (x * 1.04, 150)], "#3e2430", clip=brl)
    band = c.fill(rect(-124, 84, 248, 9), ST["dp"], clip=brl)
    c.fill(rect(-124, 84, 248, 2), ST["sh"], clip=brl)
    rim = c.fill(ell(0, 40, 114, 34), "#8a5438")
    c.shade(rim, 0, -2, "#c07a48")
    dip = key(f, [(0, -34), (5, -42, "io"), (7, 10, "in"), (8, 52, "lin"), (31, 58, "out")])
    in_water = f >= 8
    wat = c.fill(ell(0, 40, 102, 26), "#163a4c")
    c.fill(ell(0, 44, 96, 20), "#1d5266", clip=wat)
    c.fill(ell(-30, 34, 40, 5), "#3f8a96", clip=wat)
    if in_water:
        t = f - 8
        gr = c.radial(0, 42, 40 + t * 0.8, 12 + t * 0.2)
        c.ramp(gr, ["#1d5266", "#5a3c50", "#a8463a", HOT[2]], dither=0.4, clip=wat & (gr > 0.05))
        for i in range(3):
            rr = (t * 5 + i * 22) % 100
            ring = c.mask(ell(0, 40, rr, rr * 0.26)) & ~c.mask(ell(0, 40, rr - 2.5, rr * 0.26 - 1.2))
            c.fill(ring & wat, "#bfeaf2", alpha=clamp(1.2 - rr / 90))
    # 날
    heat = 1.0 if f < 8 else key(f, [(8, 1.0), (22, 0.25, "out")])
    tip = dip
    L = 104
    top = tip - L
    blade = quad((-2, top - 26), (2, top - 26), (2, top), (10, top), (10, tip - 22), (0, tip),
                 (-10, tip - 22), (-10, top), (-2, top))
    above = c.mask(rect(-40, -400, 80, 440))  # 수면 위쪽만 보인다
    if f == 7:  # 스미어
        c.fill(quad((-10, -220), (10, -220), (10, 30), (0, 46), (-10, 30)), HOT[4], clip=above)
        c.fill(quad((-13, -220), (13, -220), (11, 10), (-11, 10)), HOT[2], clip=above, alpha=0.5)
    else:
        for dx in (-4, 4):  # 슴베를 문 집게
            tg = c.fill(capsule((dx * 0.6 - 3, top - 16 + dx * 0.5), (170 + dx, top - 128), 2.0, 3.0), ST["dp"])
            c.shade(tg, -1, -1, ST["sh"])
        bm = c.fill(blade, mix(ST["b"], HOT[4], heat), clip=above)
        c.fill(rect(0, top - 30, 12, L + 32), mix(ST["sh"], HOT[2], heat), clip=bm)
        c.fill(rect(-10, top, 2.4, L - 22), mix(ST["hi"], WHITE, heat), clip=bm)
        c.fill(rect(-10, top, 20, 2), mix(ST["dp"], HOT[1], heat), clip=bm)
        c.fill(quad((-1.6, tip - L + 12), (1.6, tip - L + 12), (1.6, tip - 34), (0, tip - 28), (-1.6, tip - 34)),
               mix(ST["dp"], HOT[1], heat), clip=bm)
        if heat > 0.3:
            c.glow(bm, HOT[2], r=5, strength=heat * 0.7)
    c.fill(ell(0, 40, 13, 3.5), "#bfeaf2" if in_water else "#163a4c", alpha=1 if in_water else 0)
    # 김과 물보라
    if in_water:
        t = f - 8
        for x, y, kk, i in burst(21, 26, t, speed=(4, 11), gravity=0.5, drag=0.88, life=(8, 16), ang=(215, 325), origin=(0, 38)):
            c.fill(ell(x, y, 2.4 * (1 - kk) + 0.8, 3.2 * (1 - kk) + 0.8), "#bfeaf2" if i % 2 else WHITE)
        puffs = []
        for i in range(54):
            born = rnd(i, 1) * 14
            age = t - born
            if age <= 0:
                continue
            an = math.radians(200 + rnd(i, 2) * 140)
            sp = 3 + rnd(i, 3) * 7
            d = sp * (1 - 0.9 ** age) / 0.1
            x = math.cos(an) * d * 1.5
            y = 34 + math.sin(an) * d - age * 2.4
            r = 5 + age * (1.5 + rnd(i, 4) * 1.3)
            puffs.append((r, x, y, i))
        for i in range(100, 110):
            puffs.append((6 + min(t, 12) * 0.9 + rnd(i, 4) * 3, (rnd(i, 1) - 0.5) * 50, 34 - rnd(i, 2) * 10 - t * 0.25, i))
        if puffs:  # 반투명한 김: 덩어리 윤곽 -> 본체 -> 덩어리마다 밝은 윗면
            lay = c.layer()
            cloud = lay.mask([ell(x, y, r, r * 0.9) for r, x, y, i in puffs])
            lay.fill(lay.shift(cloud, 0, 3), "#7d7191")
            lay.fill(cloud, "#d9cfda")
            lay.fill([ell(x - r * 0.1, y - r * 0.2, r * 0.74, r * 0.62) for r, x, y, i in puffs], WHITE, clip=cloud)
            c.comp(lay, 1.0)
    if f == 8:
        c.impact("#14060e", "#fff6d0", thr=120)
        c.speedlines(0, 40, n=30, seed=3, c="#fff6d0", r0=70, r1=520, width=(0.8, 3.2))
    if f == 9:
        c.flash(WHITE, 0.6)
    c.flash(WHITE, key(f, [(22, 0), (31, 1.0, "in")]))


# ----------------------------------------------------------------------------
# 숏 6: 완성 (히어로 숏)
# ----------------------------------------------------------------------------
def hero_pose(c, p, breath, sway, hand, grip=72.0, glint=-1.0, mouth="grin", eye="open", lift=0.3, up=1.0):
    """검을 치켜든 자세. up=0(팔 내림)..1(치켜듦). 팔만 움직이지 않는다:
    든 쪽 어깨가 올라가고, 몸통이 그쪽으로 들리고, 머리는 반대로 살짝 기울어 균형을 잡는다."""
    rs = (30.5, 11 - breath - 5.0 * up)
    ls = (-29, 12 - breath + 1.5 * up)
    el0 = ik2(rs, hand, 34, 38, 1)  # 검은 아래팔 방향에서 grip 도만큼 벌어진다(손목은 고정). 그리기 전에 미리 구한다
    ang = math.degrees(math.atan2(hand[1] - el0[1], hand[0] - el0[0])) + grip
    with c.xf(rot=-2.5 * up, pivot=(0, 70)):
        body = torso(c, lx=-1, breath=breath, up=up)
        arm(c, ls, (-37, 54), bend=1, lx=-1, fist=1, name="왼팔", over=body)  # 허리에 올린 팔도 어깨와 소매가 보인다
        with c.xf(0, -breath, rot=2.0 * up, pivot=(0, -6)):
            head(c, gog="up", mouth=mouth, eye=eye, brow=0.5, sway=sway, lx=-1, tail=-1, lift=lift)
        sword(c, hand, ang, glint=glint)
        el, hand = arm(c, rs, hand, bend=1, lx=-1, name="오른팔", over=body)
        c.hold("오른팔", ang)
        n = math.hypot(hand[0] - el[0], hand[1] - el[1]) or 1.0
        with c.part("오른팔.hand"):
            grip_hand(c, hand, ang, fore=((hand[0] - el[0]) / n, (hand[1] - el[1]) / n))
    return ang


@film.shot("완성", 72, "검을 치켜든다. 빛줄기 배경, 날을 타고 반짝임, 타이틀 카드")
def s_hero(c, f, u):
    p = on(f, 2)  # 포즈는 2프레임씩
    cam = key(f, [(0, (36, -18, 1.7)), (7, (38, -42, 1.4), "snap"), (33, (40, -42, 1.4), "lin"), (38, (30, -41, 1.4), "out"), (71, (30, -41, 1.44), "lin")])
    c.camera(*cam)
    # 배경: 방사 그라디언트 + 서로 반대로 도는 빛줄기 두 겹
    c.ramp(c.radial(44, -60, 250, 190), ["#3a1638", "#7a2244", "#c23c3c", "#ee6f2e", "#ffb347", "#ffe690"],
           dither=0.25)
    lay = c.layer()
    lay.rays(44, -58, n=12, phase=p * 0.8, c="#fff1b0", r0=46, r1=520, duty=0.4)
    c.comp(lay, 0.2, mode="add")
    lay = c.layer()
    lay.rays(44, -58, n=6, phase=-p * 0.5 + 11, c="#ffffff", r0=80, r1=520, duty=0.22)
    c.comp(lay, 0.14, mode="add")
    c.dark(1 - c.radial(192, 108, 400, 250, screen=True), "#3a1638", strength=0.6, steps=3)

    # 포즈: 팔을 아래에서 위로 치켜든다(스냅 + 오버슈트), 몸은 살짝 눌렸다가 솟는다
    raise_u = key(p, [(0, 0.0), (6, 1.0, "back")])
    hand = lerp((54, 50), (52.5, -42), raise_u)   # 손은 머리 옆 위로: 팔꿈치는 바깥, 아래팔은 안쪽 위로 기운다
    up = clamp(raise_u)
    lift = key(p, [(0, 1.0), (10, 0.35, "out")]) + math.sin(p * 0.35) * 0.06
    sway = math.sin(p * 0.42) * 1.2
    breath = math.sin(p * 0.2) * 0.8
    bob = key(p, [(0, 4), (6, -2, "snap"), (12, 0, "io")])
    blink = p in (36, 38)
    glint = (p - 14) / 10 if p >= 14 else -1

    lay = c.layer()
    with lay.xf(0, bob):
        ang = hero_pose(lay, p, breath, sway, hand, 72.0, glint, eye="closed" if blink else "open", lift=lift, up=up)
    c.comp(lay, outline="#4a1630")

    # 칼끝 반짝임
    tx, ty = hand[0] + math.cos(math.radians(ang)) * 96, hand[1] + math.sin(math.radians(ang)) * 96
    ca, sa = math.cos(math.radians(-2.5 * up)), math.sin(math.radians(-2.5 * up))
    tip = (tx * ca - (ty - 70) * sa, 70 + tx * sa + (ty - 70) * ca + bob)  # 몸통 기울임만큼 칼끝도 돈다
    if 24 <= p < 40:
        k = key(p, [(24, 0.2), (26, 1.0, "snap"), (40, 0.0, "in")])
        star(c, tip[0], tip[1], 20 * k, rot=p * 3)
        star(c, tip[0], tip[1], 11 * k, colr=HOT[4], rot=45 + p * 3)


    # 타이틀 카드: 화면 왼쪽 아래에서 크게 들어와 쾅 하고 멈춘다(화면 좌표). 얼굴과 든 팔은 가리지 않는다.
    if f >= 34:
        big = f < 36
        off = 0 if big else key(f, [(36, 26), (40, 0, "back")])
        keep, c.M = c.M, __import__("numpy").eye(3)
        band = c.mask(quad((-6, 172), (132 - off, 172), (122 - off, 197), (-6, 197)))
        if not big:
            c.fill(c.shift(band, 3, 3), "#3a1638")
            c.fill(band, INK)
            c.fill(c.mask(quad((-6, 172), (132 - off, 172), (131 - off, 174), (-6, 174))), BR["b"])
        c.M = keep
        c.text("강화 성공!", 96 if big else 62, 176 if big else 185, size=20, c="#fff2c0", outline=INK,
               shadow=("#3a1638", 2, 2), scale=2 if big else 1)
        if 36 <= f < 41:
            c.shake = shake(f, 36, 4, 5, seed=4)
        if f == 35:
            c.flash(WHITE, 0.4)
    c.flash(WHITE, key(f, [(0, 1.0), (6, 0.0, "out")]))


if __name__ == "__main__":
    out = os.path.join(HERE, "out")
    if len(sys.argv) > 2 and sys.argv[1] == "still":
        film.still(sys.argv[2], int(sys.argv[3]), scale=3, path=os.path.join(out, "still.png"))
    elif len(sys.argv) > 2 and sys.argv[1] == "strip":
        fr = [int(x) for x in sys.argv[3].split(",")]
        film.strip(sys.argv[2], fr, os.path.join(out, "strip.png"), scale=2, cols=3)
    elif len(sys.argv) > 1 and sys.argv[1] == "sheet":
        film.render(out, mp4=False, gif=False, sheet_every=int(sys.argv[2]) if len(sys.argv) > 2 else 4)
    else:
        film.render(out)
